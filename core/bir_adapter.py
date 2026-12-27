"""Production-safe BIR zonal lookup over SQLite or JSON.

A missing, corrupt, or incomplete index returns no match. Pricing then falls
back to the 84-city table. Lookups never raise into the API.
"""

from __future__ import annotations

import csv
import json
import logging
import os
import re
import sqlite3
import statistics
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DEFAULT_SQLITE = Path(os.getenv("PHLV_BIR_DB", DATA_DIR / "bir_zonal.sqlite"))
DEFAULT_JSON = Path(os.getenv("PHLV_BIR_JSON", DATA_DIR / "bir_zonal.json"))

SCHEMA = """
CREATE TABLE zonal (
    region TEXT, province TEXT, province_key TEXT,
    municipality TEXT, muni_key TEXT, is_city INTEGER,
    area_key TEXT, area_source TEXT, zone_key TEXT,
    barangay TEXT, zone_label TEXT,
    street TEXT, street_key TEXT, vicinity TEXT, vicinity_key TEXT,
    classification TEXT, land_group TEXT, value REAL,
    do_ref TEXT, do_year INTEGER, do_year_parsed INTEGER,
    rdo TEXT, source_url TEXT
);
CREATE INDEX zonal_muni ON zonal (muni_key);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""

_ABBREV = {
    "street": "st",
    "avenue": "ave",
    "road": "rd",
    "boulevard": "blvd",
    "pob": "poblacion",
    "brgy": "",
    "barangay": "",
    "continuation": "",
}


def norm_place(text: str | None) -> str:
    """Lookup key: lowercase, no punctuation, no leading City of or trailing City."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text.replace("\ufffd", "n")).encode("ascii", "ignore").decode()
    text = re.sub(r"\(.*?\)", " ", text.lower())
    words = [_ABBREV.get(w, w) for w in re.sub(r"[^a-z0-9]+", " ", text).split()]
    key = " ".join(w for w in words if w)
    key = re.sub(r"^(city of|municipality of) ", "", key)
    return re.sub(r" city$", "", key).strip()


def parse_do_year(do_str: str | None) -> int | None:
    match = re.search(r"(19|20)\d{2}", do_str or "")
    return int(match.group(0)) if match else None


def land_group_for(land_class: str | None) -> tuple[str | None, str]:
    """Return (exact BIR code or None, land group)."""
    raw = (land_class or "residential").strip()
    if raw.lower() in ("residential", "commercial", "agricultural", "industrial", "other"):
        return None, raw.lower()
    code = raw.upper()
    if code.startswith("RR"):
        return code, "residential"
    if code.startswith("CR"):
        return code, "commercial"
    if re.fullmatch(r"I\d*", code):
        return code, "industrial"
    if re.fullmatch(r"A[\d/A]*", code):
        return code, "agricultural"
    return code, "other"


def _area_matches(key: str, query: str) -> bool:
    """Exact zone match, or a numbered range such as POBLACION 1-12."""
    if not key or not query:
        return False
    if key == query:
        return True
    ranged = re.fullmatch(r"(.+?) (\d+) (\d+)", key)
    if not ranged:
        return False
    name, start, end = ranged.group(1), int(ranged.group(2)), int(ranged.group(3))
    if query == name:
        return True
    numbered = re.fullmatch(rf"{re.escape(name)} (\d+)", query)
    return bool(numbered) and start <= int(numbered.group(1)) <= end


@dataclass(frozen=True)
class ZonalRow:
    province_key: str
    region: str
    province: str
    municipality: str
    is_city: bool
    area_key: str
    area_source: str
    zone_key: str
    area_name: str
    street_key: str
    vicinity_key: str
    classification: str
    land_group: str
    value: float
    do_ref: str | None
    do_year: int | None
    do_year_parsed: bool
    rdo: str
    source_url: str | None


def _row_from_mapping(raw: dict) -> tuple | None:
    municipality = str(raw.get("municipality") or raw.get("municipality_name") or "").strip()
    value = raw.get("value", raw.get("value_php_per_sqm"))
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if not municipality or value <= 0:
        return None
    barangay = str(raw.get("barangay") or raw.get("barangay_name") or "").strip()
    zone = str(raw.get("zone_label") or "").strip()
    area_source = str(raw.get("area_source") or "").strip()
    if not area_source:
        area_source = "barangay" if barangay else "zone_label"
    area_key = norm_place(barangay) if area_source == "barangay" and barangay else norm_place(zone)
    do_ref = str(raw.get("do_ref") or raw.get("department_order") or "").strip() or None
    year = raw.get("do_year")
    parsed = raw.get("do_year_parsed")
    if year in (None, ""):
        year = parse_do_year(do_ref)
        parsed = year is not None
    else:
        year = int(year)
        parsed = bool(parsed) if parsed not in (None, "") else True
    if not parsed:
        year = None
    street = str(raw.get("street") or raw.get("street_subdivision") or "").strip()
    vicinity = str(raw.get("vicinity") or "").strip()
    province = str(raw.get("province") or raw.get("province_name") or "").strip()
    classification = str(raw.get("classification") or "").strip().upper()
    land_group = str(raw.get("land_group") or "").strip().lower() or land_group_for(classification)[1]
    is_city = raw.get("is_city")
    if is_city in (None, ""):
        is_city = bool(re.search(r"^city of\b|\bcity$", municipality.lower()))
    return (
        str(raw.get("region") or raw.get("region_name") or "").strip(),
        province,
        norm_place(province),
        municipality,
        norm_place(municipality),
        int(bool(int(is_city)) if str(is_city).isdigit() else bool(is_city)),
        area_key,
        area_source,
        norm_place(zone),
        barangay or None,
        zone or None,
        street or None,
        norm_place(street) or None,
        vicinity or None,
        norm_place(vicinity) or None,
        classification,
        land_group,
        value,
        do_ref,
        year,
        int(bool(parsed)),
        str(raw.get("rdo") or "").strip(),
        str(raw.get("source_url") or raw.get("source_attachment_url") or "").strip() or None,
    )


def build_sqlite_from_rows(rows: list[dict], out: Path, meta: dict[str, str] | None = None) -> dict[str, str]:
    """Write a stdlib SQLite index. Used by tests and by the local index builder."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    kept = 0
    batch: list[tuple] = []
    for raw in rows:
        packed = _row_from_mapping(raw)
        if packed is None:
            continue
        batch.append(packed)
        kept += 1
        if len(batch) >= 5000:
            con.executemany(f"INSERT INTO zonal VALUES ({','.join('?' * 23)})", batch)
            batch.clear()
    if batch:
        con.executemany(f"INSERT INTO zonal VALUES ({','.join('?' * 23)})", batch)
    stats = {"rows": str(kept), **(meta or {})}
    con.executemany("INSERT INTO meta VALUES (?, ?)", stats.items())
    con.commit()
    con.execute("VACUUM")
    con.close()
    tmp.replace(out)
    return stats


def build_sqlite_from_csv(csv_path: Path, out: Path, meta: dict[str, str] | None = None) -> dict[str, str]:
    with csv_path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return build_sqlite_from_rows(rows, out, meta)


def load_json_rows(path: Path) -> tuple[list[dict], dict[str, str]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        return payload, {"source": str(path), "rows": str(len(payload))}
    rows = payload.get("rows") or payload.get("zonal") or []
    meta = {str(k): str(v) for k, v in (payload.get("meta") or {}).items()}
    meta.setdefault("source", str(path))
    meta.setdefault("rows", str(len(rows)))
    return list(rows), meta


class BirIndex:
    """Read-only SQLite or JSON index. Failures become an empty index."""

    def __init__(self, sqlite_path: Path | None = None, json_path: Path | None = None):
        self.sqlite_path = Path(sqlite_path) if sqlite_path else DEFAULT_SQLITE
        self.json_path = Path(json_path) if json_path else DEFAULT_JSON
        self.meta: dict[str, str] = {}
        self.source: str | None = None
        self._con: sqlite3.Connection | None = None
        self._json_rows: dict[str, tuple[ZonalRow, ...]] = {}
        self._cache: dict[str, tuple[ZonalRow, ...]] = {}
        self._open()

    def _open(self) -> None:
        if self.sqlite_path.is_file():
            self._open_sqlite(self.sqlite_path)
            if self._con is not None:
                return
        if self.json_path.is_file():
            self._open_json(self.json_path)

    def _open_sqlite(self, path: Path) -> None:
        con = None
        try:
            con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
            self.meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
            con.execute("SELECT muni_key, value FROM zonal LIMIT 1").fetchall()
            self._con = con
            self.source = str(path)
        except sqlite3.Error as exc:
            if con is not None:
                con.close()
            self.meta = {}
            log.warning("BIR SQLite index at %s is unreadable (%s)", path, exc)

    def _open_json(self, path: Path) -> None:
        try:
            rows, meta = load_json_rows(path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            log.warning("BIR JSON index at %s is unreadable (%s)", path, exc)
            return
        grouped: dict[str, list[ZonalRow]] = {}
        for raw in rows:
            packed = _row_from_mapping(raw)
            if packed is None:
                continue
            row = ZonalRow(
                packed[2], packed[0], packed[1], packed[3], bool(packed[5]),
                packed[6], packed[7], packed[8], packed[9] or packed[10] or "",
                packed[12] or "", packed[14] or "", packed[15], packed[16], packed[17],
                packed[18], packed[19], bool(packed[20]), packed[21], packed[22],
            )
            grouped.setdefault(packed[4], []).append(row)
        self._json_rows = {key: tuple(val) for key, val in grouped.items()}
        self.meta = meta
        self.source = str(path)

    @property
    def available(self) -> bool:
        return self._con is not None or bool(self._json_rows)

    @property
    def row_count(self) -> int:
        if self.meta.get("rows", "").isdigit():
            return int(self.meta["rows"])
        if self._con is not None:
            try:
                return int(self._con.execute("SELECT COUNT(*) FROM zonal").fetchone()[0])
            except sqlite3.Error:
                return 0
        return sum(len(rows) for rows in self._json_rows.values())

    def close(self) -> None:
        if self._con is not None:
            self._con.close()
            self._con = None

    def rows_for(self, muni_key: str) -> tuple[ZonalRow, ...]:
        if not muni_key:
            return ()
        if muni_key in self._cache:
            return self._cache[muni_key]
        rows: tuple[ZonalRow, ...] = ()
        if self._con is not None:
            try:
                cur = self._con.execute(
                    "SELECT province_key, region, province, municipality, is_city, area_key, area_source, zone_key,"
                    " COALESCE(barangay, zone_label, ''), COALESCE(street_key, ''), COALESCE(vicinity_key, ''),"
                    " classification, land_group, value, do_ref, do_year, do_year_parsed, rdo, source_url"
                    " FROM zonal WHERE muni_key = ? AND value > 0",
                    (muni_key,),
                )
                rows = tuple(ZonalRow(*item[:4], bool(item[4]), *item[5:16], bool(item[16]), *item[17:]) for item in cur)
            except sqlite3.Error as exc:
                log.warning("BIR lookup failed (%s)", exc)
                return ()
        else:
            rows = self._json_rows.get(muni_key, ())
        if len(self._cache) > 256:
            self._cache.clear()
        self._cache[muni_key] = rows
        return rows

    def lookup(
        self,
        municipality: str | None,
        barangay: str | None = None,
        street: str | None = None,
        province: str | None = None,
        land_class: str | None = None,
    ) -> dict | None:
        rows = self.rows_for(norm_place(municipality))
        if not rows:
            return None
        provinces = {row.province_key for row in rows}
        if len(provinces) > 1:
            province_key = norm_place(province)
            if province_key not in provinces:
                return None
            rows = tuple(row for row in rows if row.province_key == province_key)

        exact_class, group = land_group_for(land_class)

        def by_class(candidates: list[ZonalRow] | tuple[ZonalRow, ...]) -> tuple[list[ZonalRow], bool]:
            if exact_class:
                exact = [row for row in candidates if row.classification == exact_class]
                if exact:
                    return exact, False
            return [row for row in candidates if row.land_group == group], bool(exact_class)

        street_key = norm_place(street)
        by_brgy: list[ZonalRow] = []
        by_zone: list[ZonalRow] = []
        barangay_key = norm_place(barangay)
        for query in dict.fromkeys((barangay_key, re.sub(r"\s*\bpoblacion\b\s*", " ", barangay_key).strip())):
            if query:
                by_brgy = [row for row in rows if row.area_source == "barangay" and row.area_key == query]
                by_zone = [] if by_brgy else [
                    row for row in rows if _area_matches(row.area_key, query) or _area_matches(row.zone_key, query)
                ]
            if by_brgy or by_zone:
                break
        area_rows = by_brgy or by_zone

        picked: list[ZonalRow] = []
        tier = None
        class_fallback = False
        if street_key:
            on_street = [row for row in (area_rows or rows) if street_key in (row.street_key, row.vicinity_key)]
            picked, class_fallback = by_class(on_street)
            tier = "street"
        if not picked and area_rows:
            picked, class_fallback = by_class(area_rows)
            tier = "barangay" if by_brgy else "zone_label"
        if not picked:
            picked, class_fallback = by_class(rows)
            tier = "municipality"
        if not picked:
            return None

        (do_ref, do_year, parsed), _ = Counter((row.do_ref, row.do_year, row.do_year_parsed) for row in picked).most_common(1)[0]
        first = picked[0]
        return {
            "value": statistics.median(row.value for row in picked),
            "tier": tier,
            "rows": len(picked),
            "classification": None if class_fallback else exact_class,
            "land_group": group,
            "class_fallback": class_fallback,
            "do_ref": do_ref,
            "do_year": do_year if parsed else None,
            "do_year_parsed": parsed,
            "municipality": first.municipality,
            "province": first.province,
            "region": first.region,
            "is_city": first.is_city,
            "area": first.area_name if tier != "municipality" else None,
            "rdo": first.rdo,
            "source_url": first.source_url,
        }


_INDEX: BirIndex | None = None


def bir_index() -> BirIndex:
    global _INDEX
    if _INDEX is None:
        _INDEX = BirIndex()
    return _INDEX


def use_bir_index(sqlite_path: Path | None = None, json_path: Path | None = None) -> BirIndex:
    global _INDEX
    if _INDEX is not None:
        _INDEX.close()
    _INDEX = BirIndex(sqlite_path=sqlite_path, json_path=json_path or Path("__missing_bir_index__.json"))
    return _INDEX
