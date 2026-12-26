"""Deterministic macro-indexed land valuation.

When a BIR zonal value is found:

    p50 = Z_BIR(t0) x M_time x M_econ x M_gap x M_site
    p10 and p90 use the low and high ends of M_gap
    estimate and p10 never fall below Z_BIR(t0)

When the BIR lookup misses, the engine uses the 84-city fallback table:
five nearest cities, MAD outlier rejection, then 4 km / 18 km distance decay.
"""

from __future__ import annotations

import csv
import json
import logging
import math
import os
import statistics
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from core.bir_adapter import bir_index, norm_place
from core.confidence import confidence_label, confidence_score

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
FALLBACK_CSV = Path(os.getenv("PHLV_FALLBACK_CSV", DATA_DIR / "reference_prices_fallback.csv"))
MACRO_FILE = Path(os.getenv("PHLV_MACRO_FILE", DATA_DIR / "macro_indices.sample.json"))
if not MACRO_FILE.is_file() and (DATA_DIR / "macro_indices.json").is_file():
    MACRO_FILE = DATA_DIR / "macro_indices.json"

MAD_K = 3.0
RURAL_LOW, RURAL_HIGH = 300.0, 2500.0
RURAL_MID = math.sqrt(RURAL_LOW * RURAL_HIGH)
TOWN_LOW, TOWN_HIGH = 1500.0, 6000.0
TOWN_MID = math.sqrt(TOWN_LOW * TOWN_HIGH)
GAP_RANGES = {
    "urban_commercial": (1.35, 1.90),
    "provincial": (1.20, 1.55),
}
ECON_TREND, ECON_ELASTICITY = 5.0, 2.0
M_ECON_LIMITS = (0.90, 1.25)

REGION_ALIASES = {
    "metro manila": "Metro Manila",
    "national capital region": "Metro Manila",
    "ncr": "Metro Manila",
    "region xiii": "Caraga",
    "region xiii caraga": "Caraga",
    "caraga": "Caraga",
    "calabarzon": "Calabarzon",
    "region iv a": "Calabarzon",
    "negros island region": "Negros Island Region",
    "nir": "Negros Island Region",
    "negros occidental": "Negros Island Region",
}


@dataclass(frozen=True)
class RefLocality:
    locality: str
    province: str
    region: str
    lat: float
    lon: float
    tier: str
    price_low: float
    price_high: float

    @property
    def price_mid(self) -> float:
        return math.sqrt(self.price_low * self.price_high)


def _load_localities() -> list[RefLocality]:
    with FALLBACK_CSV.open(newline="", encoding="utf-8") as handle:
        return [
            RefLocality(
                locality=row["locality"],
                province=row["province"],
                region=row["region"],
                lat=float(row["lat"]),
                lon=float(row["lon"]),
                tier=row["tier"],
                price_low=float(row["price_low"]),
                price_high=float(row["price_high"]),
            )
            for row in csv.DictReader(handle)
        ]


LOCALITIES = _load_localities()


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def nearest(lat: float, lon: float, k: int = 5) -> list[tuple[RefLocality, float]]:
    ranked = sorted(((row, haversine_km(lat, lon, row.lat, row.lon)) for row in LOCALITIES), key=lambda item: item[1])
    return ranked[:k]


def region_name(raw: str | None, lat: float | None = None, lon: float | None = None) -> str | None:
    if raw:
        key = norm_place(raw)
        if key in REGION_ALIASES:
            return REGION_ALIASES[key]
        for locality in LOCALITIES:
            if norm_place(locality.region) == key:
                return locality.region
        if "caraga" in key or key.endswith("xiii"):
            return "Caraga"
        if "national capital" in key or key == "ncr":
            return "Metro Manila"
    if lat is not None and lon is not None:
        return nearest(lat, lon, 1)[0][0].region
    return None


_MACRO_CACHE: dict | None | bool = False


def load_macro(path: Path | None = None) -> dict | None:
    global _MACRO_CACHE
    target = Path(path or MACRO_FILE)
    if path is None and _MACRO_CACHE is not False:
        return _MACRO_CACHE  # type: ignore[return-value]
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        for key in ("rppi", "cpi", "cmpi", "grdp_growth", "gdp_growth"):
            if not isinstance(data.get(key), dict):
                raise ValueError(f"missing {key}")
        if path is None:
            _MACRO_CACHE = data
        return data
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        log.warning("Macro indices at %s unusable (%s)", target, exc)
        if path is None:
            _MACRO_CACHE = None
        return None


def reload_macro() -> dict | None:
    global _MACRO_CACHE
    _MACRO_CACHE = False
    return load_macro()


def _rate(series: dict, year: int, month: int) -> float:
    for key in (f"{year}-{month:02d}", f"{year}-Q{(month - 1) // 3 + 1}", str(year)):
        if isinstance(series.get(key), (int, float)):
            return float(series[key])
    periods = sorted(k for k, v in series.items() if str(k)[:4].isdigit() and isinstance(v, (int, float)))
    if not periods:
        return 0.0
    return float(series[periods[-1] if str(year) > periods[-1][:4] else periods[0]])


def compound(series: dict, start: date, end: date) -> float:
    if end <= start:
        return 1.0
    log_growth = 0.0
    year, month = start.year, start.month
    while (year, month) < (end.year, end.month):
        log_growth += math.log1p(_rate(series, year, month) / 100) / 12
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return math.exp(log_growth)


def _series(block: dict, region: str | None, default: str) -> dict:
    found = block.get(region) if region else None
    return found if isinstance(found, dict) else block.get(default, {})


def macro_multipliers(region: str | None, do_year: int, today: date) -> tuple[float, float]:
    macro = load_macro()
    if macro is None:
        return 1.0, 1.0
    t0 = date(do_year, 7, 1)
    weights = macro.get("weights", {}).get("time", {"rppi": 0.6, "cpi": 0.3, "cmpi": 0.1})
    rppi = macro["rppi"].get("NCR" if region == "Metro Manila" else "AONCR", {})
    log_time = (
        weights["rppi"] * math.log(compound(rppi, t0, today))
        + weights["cpi"] * math.log(compound(_series(macro["cpi"], region, "national"), t0, today))
        + weights["cmpi"] * math.log(compound(_series(macro["cmpi"], region, "national"), t0, today))
    )
    econ_w = macro.get("weights", {}).get("econ", {"regional": 0.7, "national": 0.3})
    gdp_years = sorted(k for k, v in macro["gdp_growth"].items() if str(k).isdigit() and isinstance(v, (int, float)))
    national = float(macro["gdp_growth"][gdp_years[-1]]) if gdp_years else ECON_TREND
    regional = float(macro["grdp_growth"].get(region, national)) if region else national
    growth = econ_w["regional"] * regional + econ_w["national"] * national
    m_econ = min(M_ECON_LIMITS[1], max(M_ECON_LIMITS[0], 1 + ECON_ELASTICITY * (growth - ECON_TREND) / 100))
    return math.exp(log_time), m_econ


def mad_keep_mask(values: list[float]) -> list[bool]:
    """Keep the closest value. Drop others more than 3 scaled MADs from the median."""
    if len(values) < 3:
        return [True] * len(values)
    logs = [math.log(v) for v in values]
    median = statistics.median(logs)
    mad = statistics.median(abs(v - median) for v in logs) * 1.4826
    if mad <= 0:
        return [True] * len(values)
    return [i == 0 or abs(value - median) <= MAD_K * mad for i, value in enumerate(logs)]


def _weighted_log(neighbors: list[tuple[RefLocality, float]], attr: str) -> tuple[float, list[bool]]:
    values = [getattr(row, attr) for row, _ in neighbors]
    keep = mad_keep_mask(values)
    weights = [1 / (neighbors[i][1] + 3) ** 2 for i, flag in enumerate(keep) if flag]
    logs = [math.log(values[i]) for i, flag in enumerate(keep) if flag]
    return sum(w * v for w, v in zip(weights, logs)) / sum(weights), keep


def distance_keep(km_from_nearest: float) -> float:
    """Stay at 1.0 through 4 km, then decay toward the rural floor over 18 km."""
    return max(0.1, math.exp(-max(0.0, km_from_nearest - 4.0) / 18.0))


def _blend(log_value: float, floor: float, keep: float) -> float:
    return math.exp(math.log(floor) + (log_value - math.log(floor)) * keep)


def _round10(value: float) -> float:
    return float(round(value, -1))


def _comparables(
    lat: float | None,
    lon: float | None,
    is_center: bool,
) -> tuple[dict, float | None, list[dict]]:
    if lat is None or lon is None:
        towns = sorted(row.price_mid for row in LOCALITIES if row.tier == "town")
        mid = towns[len(towns) // 2]
        return {
            "p50": _round10(mid),
            "p10": _round10(mid * 0.6),
            "p90": _round10(mid * 1.6),
            "keep": None,
        }, None, []

    neighbors = nearest(lat, lon, 5)
    closest, d0 = neighbors[0]
    log_mid, keep_mask = _weighted_log(neighbors, "price_mid")
    log_low, _ = _weighted_log(neighbors, "price_low")
    log_high, _ = _weighted_log(neighbors, "price_high")
    keep = distance_keep(d0)
    floor_low, floor_mid, floor_high = (TOWN_LOW, TOWN_MID, TOWN_HIGH) if is_center else (RURAL_LOW, RURAL_MID, RURAL_HIGH)
    comps = [
        {
            "name": row.locality,
            "province": row.province,
            "lat": row.lat,
            "lon": row.lon,
            "distance_km": round(dist, 1),
            "price_low": row.price_low,
            "price_high": row.price_high,
            "kept": keep_mask[i],
        }
        for i, (row, dist) in enumerate(neighbors)
    ]
    return {
        "p50": _round10(_blend(log_mid, floor_mid, keep)),
        "p10": _round10(_blend(log_low, floor_low, keep)),
        "p90": _round10(_blend(log_high, floor_high, keep)),
        "keep": keep,
        "closest": closest.locality,
    }, d0, comps


def estimate(
    *,
    municipality: str | None = None,
    barangay: str | None = None,
    street: str | None = None,
    province: str | None = None,
    land_class: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    area_sqm: float | None = None,
    as_of: date | None = None,
    site_multiplier: float | None = None,
    is_center: bool = False,
) -> dict:
    today = as_of or date.today()
    m_site = 1.0 if site_multiplier is None else min(1.30, max(0.75, float(site_multiplier)))
    fallback, d0, comps = _comparables(lat, lon, is_center)

    zonal = None
    if municipality:
        try:
            zonal = bir_index().lookup(municipality, barangay, street, province, land_class)
        except Exception as exc:  # a bad index must never fail the request
            log.warning("BIR lookup failed for %s: %s", municipality, exc)

    notes: list[str] = []
    if zonal is None:
        p10, p50, p90 = fallback["p10"], fallback["p50"], fallback["p90"]
        p10, p50, p90 = (_round10(v * m_site) for v in (p10, p50, p90))
        if p10 > p50:
            p10 = p50
        if p90 < p50:
            p90 = p50
        score = confidence_score("static_fallback", None, False, d0, today)
        notes.append("No BIR zonal match. Price comes from the 84-city fallback table.")
        result = {
            "method": "fallback-mad-decay-v1",
            "p10": p10,
            "p50": p50,
            "p90": p90,
            "price_per_sqm": p50,
            "total_php": None if area_sqm is None else round(p50 * area_sqm, 2),
            "bir_zonal_floor": None,
            "bir_do_ref": None,
            "bir_do_year": None,
            "bir_match_tier": "static_fallback",
            "bir_match": None,
            "multipliers": {
                "m_time": None,
                "m_econ": None,
                "m_gap": None,
                "m_gap_range": None,
                "m_gap_kind": None,
                "m_site": round(m_site, 4),
                "distance_keep": None if fallback["keep"] is None else round(fallback["keep"], 4),
            },
            "confidence_score": score,
            "confidence": confidence_label(score),
            "comps": comps,
            "as_of": today,
            "notes": notes,
        }
        return result

    z = float(zonal["value"])
    region = region_name(zonal.get("region"), lat, lon)
    year_known = bool(zonal.get("do_year_parsed") and zonal.get("do_year"))
    m_time, m_econ = macro_multipliers(region, int(zonal["do_year"] or today.year), today)
    if not year_known:
        m_time = 1.0
        notes.append("Department Order year is unknown. Time catch-up is skipped.")
    urban = bool(zonal["is_city"]) or (d0 is not None and d0 <= 8)
    gap_kind = "urban_commercial" if zonal["land_group"] == "commercial" and urban else "provincial"
    gap_lo, gap_hi = GAP_RANGES[gap_kind]
    gap_mid = math.sqrt(gap_lo * gap_hi)
    core = z * m_time * m_econ * m_site
    p10, p50, p90 = (max(z, _round10(core * gap)) for gap in (gap_lo, gap_mid, gap_hi))
    if p10 > p50:
        p10 = p50
    if p90 < p50:
        p90 = p50
    score = confidence_score(
        zonal["tier"], zonal["do_year"], zonal["do_year_parsed"], d0, today, zonal["class_fallback"]
    )
    notes.append("BIR zonal value is the legal floor. The estimate never goes below it.")
    return {
        "method": "bir-zonal-macro-v1",
        "p10": p10,
        "p50": p50,
        "p90": p90,
        "price_per_sqm": p50,
        "total_php": None if area_sqm is None else round(p50 * area_sqm, 2),
        "bir_zonal_floor": z,
        "bir_do_ref": zonal["do_ref"],
        "bir_do_year": zonal["do_year"] if year_known else None,
        "bir_match_tier": zonal["tier"],
        "bir_match": {
            "municipality": zonal["municipality"],
            "province": zonal["province"],
            "region": zonal["region"],
            "area": zonal["area"],
            "classification": zonal["classification"],
            "land_group": zonal["land_group"],
            "rows": zonal["rows"],
            "rdo": zonal["rdo"],
            "source_url": zonal["source_url"],
            "class_fallback": zonal["class_fallback"],
        },
        "multipliers": {
            "m_time": round(m_time, 4),
            "m_econ": round(m_econ, 4),
            "m_gap": round(gap_mid, 4),
            "m_gap_range": [gap_lo, gap_hi],
            "m_gap_kind": gap_kind,
            "m_site": round(m_site, 4),
            "distance_keep": None,
        },
        "confidence_score": score,
        "confidence": confidence_label(score),
        "comps": comps,
        "as_of": today,
        "notes": notes,
    }
