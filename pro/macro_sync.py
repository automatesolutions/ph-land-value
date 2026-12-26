"""Free scheduled fetchers for official Philippine macro indices.

Sources, all public and keyless:
- BSP hedonic RPPI, quarterly NCR / AONCR, official workbook download
- PSA OpenSTAT CPI and CMWPI, monthly, PXWeb REST API
- PSA OpenSTAT GRDP growth rates, annual, PXWeb REST API
- World Bank GDP, NY.GDP.MKTP.KD, JSON API

This module downloads published files and APIs. It does not scrape HTML pages.

    python -m pro.macro_sync
    python -m pro.macro_sync --out data/macro_indices.json
"""

from __future__ import annotations

import argparse
import json
import re
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data" / "macro_indices.sample.json"
DEFAULT_OUT = ROOT / "data" / "macro_indices.json"

WORLD_BANK_GDP = "https://api.worldbank.org/v2/country/PH/indicator/NY.GDP.MKTP.KD?format=json&per_page=80"
PSA_CPI_YOY = "https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/2M/PI/CPI/2018NEW/0012M4ACP23.px"
PSA_CPI_FOLDER = "https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/2M/PI/CPI/2018NEW/"
PSA_CMWPI_YOY = "https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/2M/PI/WPI/2018/0052M4ACON2.px"
PSA_CMWPI_FOLDER = "https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/2M/PI/WPI/2018/"
PSA_GRDP = "https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/2B/GP/RG/GRD/0022B5BPGD2.px"
PSA_GRDP_FOLDER = "https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/2B/GP/RG/GRD/"
BSP_RPPI_URLS = (
    "https://www.bsp.gov.ph/Statistics/Prices/RPPI.xlsx",
    "https://www.bsp.gov.ph/Statistics/Prices/rppi.xls",
)

USER_AGENT = "ph-land-value/1.0 (macro-sync; official public statistics)"
BROWSER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
MONTHS = {
    "jan": "01", "feb": "02", "mar": "03", "apr": "04", "may": "05", "jun": "06",
    "jul": "07", "aug": "08", "sep": "09", "oct": "10", "nov": "11", "dec": "12",
}
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _get(url: str, data: bytes | None = None, timeout: int = 45, browser: bool = False) -> bytes:
    headers = {
        "User-Agent": BROWSER_AGENT if browser else USER_AGENT,
        "Accept": "*/*" if browser else "application/json",
    }
    request = urllib.request.Request(url, data=data, headers=headers)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _json(url: str, data: bytes | None = None, timeout: int = 45) -> dict | list:
    return json.loads(_get(url, data=data, timeout=timeout).decode("utf-8-sig"))


def _source_date(value: str | None) -> str | None:
    text = (value or "").strip()
    return text[:10] if len(text) >= 10 else None


def _psa_updated(folder_url: str, table_id: str) -> str | None:
    items = _json(folder_url)
    if not isinstance(items, list):
        return None
    wanted = table_id if table_id.endswith(".px") else f"{table_id}.px"
    for item in items:
        if item.get("id") in {wanted, table_id}:
            return _source_date(item.get("updated"))
    return None


def fetch_world_bank_gdp() -> tuple[dict[str, float], str | None]:
    payload = _json(WORLD_BANK_GDP)
    meta = payload[0] if isinstance(payload, list) and payload else {}
    series = payload[1] if isinstance(payload, list) and len(payload) > 1 else []
    levels = {row["date"]: float(row["value"]) for row in series if row.get("value") is not None}
    years = sorted(levels)
    growth = {}
    for prev, year in zip(years, years[1:]):
        if levels[prev]:
            growth[year] = round((levels[year] / levels[prev] - 1.0) * 100.0, 3)
    published = _source_date(meta.get("lastupdated") if isinstance(meta, dict) else None)
    return growth, published


def _pxweb_metadata(url: str) -> dict:
    payload = _json(url)
    return payload if isinstance(payload, dict) else {}


def _pxweb_query(url: str, query: list[dict]) -> dict:
    body = json.dumps({"query": query, "response": {"format": "json"}}).encode("utf-8")
    payload = _json(url, data=body)
    return payload if isinstance(payload, dict) else {}


def _pick_code(variable: dict, *needles: str) -> str | None:
    texts = [t.lower() for t in variable.get("valueTexts", [])]
    values = variable.get("values", [])
    for needle in needles:
        for code, text in zip(values, texts):
            if needle in text:
                return code
    return values[0] if values else None


def _code_maps(meta: dict) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    variables = {item["code"]: item for item in meta.get("variables", [])}
    years = {}
    periods = {}
    regions = {}
    year = variables.get("Year")
    period = variables.get("Period") or variables.get("Month")
    region = variables.get("Region") or variables.get("Geolocation") or variables.get("Geographic location")
    if year:
        years = dict(zip(year.get("values", []), year.get("valueTexts", [])))
    if period:
        periods = dict(zip(period.get("values", []), period.get("valueTexts", [])))
    if region:
        regions = dict(zip(region.get("values", []), region.get("valueTexts", [])))
    return years, periods, regions


def _monthly_from_pxweb(payload: dict, meta: dict) -> dict[str, float]:
    years, periods, _ = _code_maps(meta)
    columns = [col.get("code") for col in payload.get("columns", [])]
    out = {}
    for row in payload.get("data", []):
        keys = row.get("key") or []
        raw = (row.get("values") or [None])[0]
        try:
            number = float(raw)
        except (TypeError, ValueError):
            continue
        mapped = dict(zip(columns, keys)) if columns else {}
        year_code = mapped.get("Year") or next((k for k in keys if k in years), None)
        period_code = mapped.get("Period") or mapped.get("Month") or next((k for k in keys if k in periods), None)
        year = years.get(str(year_code), str(year_code) if str(year_code).isdigit() and len(str(year_code)) == 4 else None)
        month_label = periods.get(str(period_code), str(period_code or ""))
        month = MONTHS.get(month_label.lower()[:3])
        if year and month:
            out[f"{year}-{month}"] = number
    return out


def _monthly_query(meta: dict, commodity_needles: tuple[str, ...], geo_needles: tuple[str, ...]) -> list[dict]:
    variables = {item["code"]: item for item in meta.get("variables", [])}
    geo = (
        variables.get("Geolocation")
        or variables.get("Geographic location")
        or next(iter(variables.values()), None)
    )
    commodity = variables.get("Commodity Description") or variables.get("Commodity")
    year = variables.get("Year")
    period = variables.get("Period") or variables.get("Month")
    query = []
    if geo:
        code = _pick_code(geo, *geo_needles)
        query.append({"code": geo["code"], "selection": {"filter": "item", "values": [code]}})
    if commodity:
        code = _pick_code(commodity, *commodity_needles)
        query.append({"code": commodity["code"], "selection": {"filter": "item", "values": [code]}})
    if year:
        query.append({"code": year["code"], "selection": {"filter": "item", "values": year["values"][-4:]}})
    if period:
        months = [
            value
            for value, text in zip(period["values"], period["valueTexts"])
            if text.lower()[:3] in MONTHS
        ]
        query.append({"code": period["code"], "selection": {"filter": "item", "values": months or period["values"]}})
    return query


def fetch_psa_cpi() -> tuple[dict[str, float], str | None]:
    meta = _pxweb_metadata(PSA_CPI_YOY)
    query = _monthly_query(meta, ("all items", "0 - all items"), ("philippines",))
    return _monthly_from_pxweb(_pxweb_query(PSA_CPI_YOY, query), meta), _psa_updated(PSA_CPI_FOLDER, "0012M4ACP23.px")


def fetch_psa_cmpi() -> tuple[dict[str, float], str | None]:
    meta = _pxweb_metadata(PSA_CMWPI_YOY)
    query = _monthly_query(meta, ("all items",), ("national capital region", "ncr"))
    return _monthly_from_pxweb(_pxweb_query(PSA_CMWPI_YOY, query), meta), _psa_updated(PSA_CMWPI_FOLDER, "0052M4ACON2.px")


def fetch_psa_grdp() -> tuple[dict[str, float], str | None]:
    meta = _pxweb_metadata(PSA_GRDP)
    variables = {item["code"]: item for item in meta.get("variables", [])}
    region = variables.get("Region")
    valuation = variables.get("Type of Valuation") or variables.get("Type of valuation")
    year = variables.get("Year")
    query = []
    if region:
        query.append({"code": region["code"], "selection": {"filter": "item", "values": region["values"]}})
    if valuation:
        code = _pick_code(valuation, "constant")
        query.append({"code": valuation["code"], "selection": {"filter": "item", "values": [code]}})
    if year:
        query.append({"code": year["code"], "selection": {"filter": "item", "values": year["values"][-2:]}})
    payload = _pxweb_query(PSA_GRDP, query)
    _, _, names = _code_maps(meta)
    years, _, _ = _code_maps(meta)
    latest_code = year["values"][-1] if year and year.get("values") else None
    latest_label = years.get(str(latest_code), "")
    latest_year = latest_label.split("-")[-1] if latest_label else None
    growth = {}
    columns = [col.get("code") for col in payload.get("columns", [])]
    for row in payload.get("data", []):
        keys = row.get("key") or []
        try:
            value = float((row.get("values") or [None])[0])
        except (TypeError, ValueError):
            continue
        mapped = dict(zip(columns, keys)) if columns else {}
        year_code = mapped.get("Year") or next((k for k in keys if k in years), None)
        region_code = mapped.get("Region") or next((k for k in keys if k in names), None)
        label = years.get(str(year_code), "")
        year_key = label.split("-")[-1] if label else None
        if latest_year and year_key != latest_year:
            continue
        name = names.get(str(region_code), "")
        if name and name.lower() != "philippines":
            growth[_clean_region(name)] = round(value, 3)
    return growth, _psa_updated(PSA_GRDP_FOLDER, "0022B5BPGD2.px")


def _clean_region(name: str) -> str:
    text = name.replace("..", "").strip()
    aliases = {
        "National Capital Region (NCR)": "Metro Manila",
        "Region IV-A (CALABARZON)": "Calabarzon",
        "MIMAROPA Region": "Mimaropa",
        "Region XIII (Caraga)": "Caraga",
        "Bangsamoro Autonomous Region in Muslim Mindanao (BARMM)": "Bangsamoro",
        "Cordillera Administrative Region (CAR)": "Cordillera Administrative Region",
        "Region I (Ilocos Region)": "Ilocos Region",
        "Region II (Cagayan Valley)": "Cagayan Valley",
        "Region III (Central Luzon)": "Central Luzon",
        "Region V (Bicol Region)": "Bicol Region",
        "Region VI (Western Visayas)": "Western Visayas",
        "Region VII (Central Visayas)": "Central Visayas",
        "Region VIII (Eastern Visayas)": "Eastern Visayas",
        "Region IX (Zamboanga Peninsula)": "Zamboanga Peninsula",
        "Region X (Northern Mindanao)": "Northern Mindanao",
        "Region XI (Davao Region)": "Davao Region",
        "Region XII (SOCCSKSARGEN)": "Soccsksargen",
        "Negros Island Region": "Negros Island Region",
        "Negros Island Region (NIR)": "Negros Island Region",
    }
    return aliases.get(text, text)


def fetch_bsp_rppi_workbook(dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_error: Exception | None = None
    for url in BSP_RPPI_URLS:
        try:
            payload = _get(url, timeout=60, browser=True)
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last_error = exc
            continue
        if payload[:15].lower().startswith(b"<!doctype html") or payload[:6].lower().startswith(b"<html"):
            last_error = ValueError(f"BSP returned HTML instead of a workbook from {url}")
            continue
        suffix = ".xlsx" if url.lower().endswith(".xlsx") else ".xls"
        path = dest.with_suffix(suffix)
        path.write_bytes(payload)
        return path
    raise last_error or ValueError("BSP RPPI workbook download failed")


def _cell_text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _as_number(value: object) -> float | None:
    text = _cell_text(value).replace(",", "")
    if not text or text in {".", "..", "….", "…", "-", "—"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


class _HtmlTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "tr":
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._row is not None and self._cell is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _xlsx_rows(path: Path) -> list[list[str]]:
    with zipfile.ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.findall("m:si", NS):
                shared.append("".join(node.text or "" for node in item.findall(".//m:t", NS)))
        sheet_name = next(name for name in archive.namelist() if name.startswith("xl/worksheets/sheet"))
        sheet = ET.fromstring(archive.read(sheet_name))
        grid: dict[tuple[int, int], str] = {}
        max_row = max_col = 0
        for cell in sheet.findall(".//m:c", NS):
            ref = cell.get("r") or ""
            match = re.fullmatch(r"([A-Z]+)(\d+)", ref)
            if not match:
                continue
            col = 0
            for char in match.group(1):
                col = col * 26 + (ord(char) - 64)
            row = int(match.group(2))
            if cell.get("t") == "inlineStr":
                text = "".join(node.text or "" for node in cell.findall(".//m:t", NS))
            else:
                value = cell.find("m:v", NS)
                text = value.text if value is not None and value.text is not None else ""
                if cell.get("t") == "s" and text.isdigit():
                    text = shared[int(text)]
            grid[(row, col)] = text
            max_row = max(max_row, row)
            max_col = max(max_col, col)
        return [[grid.get((r, c), "") for c in range(1, max_col + 1)] for r in range(1, max_row + 1)]


def _xls_rows(path: Path) -> list[list[str]]:
    try:
        import xlrd
    except ImportError as exc:
        raise RuntimeError("Install the ingest extra to parse BSP .xls workbooks: pip install -e \".[ingest]\"") from exc
    book = xlrd.open_workbook(path)
    sheet = book.sheet_by_index(0)
    return [[_cell_text(sheet.cell_value(r, c)) for c in range(sheet.ncols)] for r in range(sheet.nrows)]


def workbook_rows(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    if raw[:2] == b"PK":
        return _xlsx_rows(path)
    if raw[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return _xls_rows(path)
    text = raw.decode("utf-8", errors="ignore")
    if "<table" in text.lower() or "<html" in text.lower():
        parser = _HtmlTableParser()
        parser.feed(text)
        return parser.rows
    raise ValueError(f"Unrecognized RPPI workbook format: {path}")


def _period_headers(rows: list[list[str]]) -> dict[int, str]:
    years: dict[int, str] = {}
    quarters: dict[int, str] = {}
    for row in rows[:12]:
        year_hits = 0
        quarter_hits = 0
        for idx, cell in enumerate(row):
            text = _cell_text(cell)
            if re.fullmatch(r"20\d{2}", text):
                years[idx] = text
                year_hits += 1
            elif re.fullmatch(r"Q[1-4]", text.upper()):
                quarters[idx] = text.upper()
                quarter_hits += 1
        if year_hits >= 2 and not quarters:
            continue
        if quarter_hits >= 2:
            break
    headers = {}
    last_year = None
    width = max((len(row) for row in rows), default=0)
    for idx in range(width):
        if idx in years:
            last_year = years[idx]
        if idx in quarters and last_year:
            headers[idx] = f"{last_year}-{quarters[idx]}"
        elif idx in years and idx not in quarters:
            headers[idx] = years[idx]
    # Carry the latest year across quarter columns that sit under a merged year cell.
    carried = None
    for idx in range(width):
        if idx in years:
            carried = years[idx]
        if idx in quarters and carried:
            headers[idx] = f"{carried}-{quarters[idx]}"
    return headers


def parse_rppi_rows(rows: list[list[str]]) -> dict[str, dict[str, float]]:
    headers = _period_headers(rows)
    if not headers:
        raise ValueError("RPPI workbook has no year or quarter headers")
    area = None
    in_yoy = False
    out: dict[str, dict[str, float]] = {"NCR": {}, "AONCR": {}}
    for row in rows:
        labels = " ".join(_cell_text(cell) for cell in row[:4]).upper()
        joined = " ".join(_cell_text(cell) for cell in row).upper()
        if "AREAS OUTSIDE" in joined or re.search(r"\bAONCR\b", labels):
            area = "AONCR"
            in_yoy = False
        elif ("NATIONAL CAPITAL REGION" in joined or re.search(r"\bNCR\b", labels)) and "OUTSIDE" not in joined:
            area = "NCR"
            in_yoy = False
        elif "PHILIPPINES" in labels and "OUTSIDE" not in joined:
            area = None
            in_yoy = False
        if "YEAR-ON-YEAR" in joined or "YEAR ON YEAR" in joined:
            in_yoy = True
        if "QUARTER-ON-QUARTER" in joined or "QUARTER ON QUARTER" in joined:
            in_yoy = False
        if area and in_yoy and "ALL TYPES OF HOUSING" in joined:
            series = {}
            for idx, period in headers.items():
                if idx < len(row):
                    number = _as_number(row[idx])
                    if number is not None:
                        series[period] = number
            if series:
                out[area] = series
    if not out["NCR"] or not out["AONCR"]:
        raise ValueError("RPPI workbook is missing NCR or AONCR year-on-year rates")
    return out


def parse_rppi_workbook(path: Path) -> dict[str, dict[str, float]]:
    return parse_rppi_rows(workbook_rows(path))


def _latest_period(series: dict[str, float]) -> str | None:
    quarters = sorted(key for key in series if re.fullmatch(r"20\d{2}-Q[1-4]", key))
    if quarters:
        return quarters[-1]
    years = sorted(key for key in series if re.fullmatch(r"20\d{2}", key))
    return years[-1] if years else None


def _set_published(sample: dict, key: str, published: str | None, period: str | None = None) -> None:
    block = sample.setdefault("publications", {}).setdefault(key, {})
    if published:
        block["published"] = published
    if period:
        block["period"] = period


def sync(out: Path = DEFAULT_OUT) -> dict:
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    report = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ok": [], "failed": []}

    try:
        gdp, published = fetch_world_bank_gdp()
        if gdp:
            sample["gdp_growth"] = {**sample.get("gdp_growth", {}), **gdp}
            latest = max((year for year in gdp if str(year).isdigit()), default=None)
            _set_published(sample, "gdp", published, latest)
            report["ok"].append("world_bank_gdp")
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError) as exc:
        report["failed"].append({"source": "world_bank_gdp", "error": str(exc)})

    try:
        cpi, published = fetch_psa_cpi()
        if cpi:
            sample.setdefault("cpi", {}).setdefault("national", {}).update(cpi)
            _set_published(sample, "cpi", published, max(cpi))
            report["ok"].append("psa_cpi")
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
        report["failed"].append({"source": "psa_cpi", "error": str(exc)})

    try:
        cmpi, published = fetch_psa_cmpi()
        if cmpi:
            sample.setdefault("cmpi", {}).setdefault("national", {}).update(cmpi)
            sample.setdefault("cmpi", {})["status"] = "live"
            sample["cmpi"]["source"] = "PSA CMWPI year-on-year percent, NCR all items."
            _set_published(sample, "cmpi", published, max(cmpi))
            report["ok"].append("psa_cmpi")
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
        report["failed"].append({"source": "psa_cmpi", "error": str(exc)})

    try:
        grdp, published = fetch_psa_grdp()
        if grdp:
            sample.setdefault("grdp_growth", {}).update(grdp)
            _set_published(sample, "grdp", published)
            report["ok"].append("psa_grdp")
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
        report["failed"].append({"source": "psa_grdp", "error": str(exc)})

    workbook = ROOT / "data" / "rppi.xlsx"
    try:
        saved = fetch_bsp_rppi_workbook(workbook)
        parsed = parse_rppi_workbook(saved)
        sample.setdefault("rppi", {})["NCR"] = parsed["NCR"]
        sample["rppi"]["AONCR"] = parsed["AONCR"]
        sample["rppi"]["source"] = "BSP RPPI year-on-year percent, all housing types."
        _set_published(sample, "rppi", None, _latest_period(parsed["NCR"]))
        report["ok"].append("bsp_rppi")
        report["rppi_workbook"] = str(saved)
    except (urllib.error.URLError, TimeoutError, ValueError, RuntimeError, OSError, zipfile.BadZipFile) as exc:
        report["failed"].append({"source": "bsp_rppi", "error": str(exc)})

    sample["as_of"] = report["fetched_at"][:7]
    sample["sync_report"] = report
    out.write_text(json.dumps(sample, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    report = sync(args.out)
    print(json.dumps(report, indent=2))
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
