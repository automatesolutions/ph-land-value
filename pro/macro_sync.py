"""Free scheduled fetchers for official Philippine macro indices.

Sources, all public and keyless:
- BSP hedonic RPPI, quarterly NCR / AONCR, official workbook download
- PSA OpenSTAT CPI and CMWPI, monthly, PXWeb REST API
- PSA OpenSTAT GRDP, annual, PXWeb REST API
- World Bank GDP, NY.GDP.MKTP.KD, JSON API

This module downloads published files and APIs. It does not scrape HTML pages.

    python -m pro.macro_sync
    python -m pro.macro_sync --out data/macro_indices.json
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data" / "macro_indices.sample.json"
DEFAULT_OUT = ROOT / "data" / "macro_indices.json"

WORLD_BANK_GDP = "https://api.worldbank.org/v2/country/PH/indicator/NY.GDP.MKTP.KD?format=json&per_page=80"
PSA_CPI_YOY = "https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/2M/PI/CPI/2018NEW/0012M4ACP23.px"
PSA_GRDP = "https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/2B/GP/RG/GRD/0012B5CPGD1.px"
BSP_RPPI_XLS = "https://www.bsp.gov.ph/Statistics/Prices/rppi.xls"

USER_AGENT = "ph-land-value/1.0 (macro-sync; official public statistics)"


def _get(url: str, data: bytes | None = None, timeout: int = 45) -> bytes:
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    if data is not None:
        request.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def fetch_world_bank_gdp() -> dict[str, float]:
    payload = json.loads(_get(WORLD_BANK_GDP).decode("utf-8"))
    series = payload[1] if isinstance(payload, list) and len(payload) > 1 else []
    levels = {row["date"]: float(row["value"]) for row in series if row.get("value") is not None}
    years = sorted(levels)
    growth = {}
    for prev, year in zip(years, years[1:]):
        if levels[prev]:
            growth[year] = round((levels[year] / levels[prev] - 1.0) * 100.0, 3)
    return growth


def _pxweb_metadata(url: str) -> dict:
    return json.loads(_get(url).decode("utf-8"))


def _pxweb_query(url: str, query: list[dict]) -> dict:
    body = json.dumps({"query": query, "response": {"format": "json"}}).encode("utf-8")
    return json.loads(_get(url, data=body).decode("utf-8"))


def _pick_code(variable: dict, *needles: str) -> str | None:
    texts = [t.lower() for t in variable.get("valueTexts", [])]
    values = variable.get("values", [])
    for needle in needles:
        for code, text in zip(values, texts):
            if needle in text:
                return code
    return values[0] if values else None


def fetch_psa_cpi() -> dict[str, float]:
    meta = _pxweb_metadata(PSA_CPI_YOY)
    variables = {item["code"]: item for item in meta.get("variables", [])}
    geo = variables.get("Geolocation") or next(iter(variables.values()))
    commodity = variables.get("Commodity Description") or variables.get("Commodity")
    year = variables.get("Year")
    period = variables.get("Period") or variables.get("Month")
    query = []
    if geo:
        code = _pick_code(geo, "philippines")
        query.append({"code": geo["code"], "selection": {"filter": "item", "values": [code]}})
    if commodity:
        code = _pick_code(commodity, "all items", "0 - all items")
        query.append({"code": commodity["code"], "selection": {"filter": "item", "values": [code]}})
    if year:
        query.append({"code": year["code"], "selection": {"filter": "item", "values": year["values"][-4:]}})
    if period:
        months = [v for v, t in zip(period["values"], period["valueTexts"]) if t.lower()[:3] in {
            "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"
        }]
        query.append({"code": period["code"], "selection": {"filter": "item", "values": months or period["values"]}})
    data = _pxweb_query(PSA_CPI_YOY, query)
    return _jsonstat_monthly(data)


def _jsonstat_monthly(payload: dict) -> dict[str, float]:
    dataset = payload.get("dataset") or payload
    dims = dataset.get("dimension") or dataset.get("id")
    values = dataset.get("value")
    if not isinstance(values, list):
        return {}
    # PXWeb json format: {"columns": [...], "data": [{"key": [...], "values": [...]}]}
    if "data" in payload:
        out = {}
        month_map = {
            "jan": "01", "feb": "02", "mar": "03", "apr": "04", "may": "05", "jun": "06",
            "jul": "07", "aug": "08", "sep": "09", "oct": "10", "nov": "11", "dec": "12",
        }
        for row in payload["data"]:
            keys = row.get("key") or []
            raw = (row.get("values") or [None])[0]
            try:
                number = float(raw)
            except (TypeError, ValueError):
                continue
            year = next((k for k in keys if str(k).isdigit() and len(str(k)) == 4), None)
            month = next((month_map[str(k).lower()[:3]] for k in keys if str(k).lower()[:3] in month_map), None)
            if year and month:
                out[f"{year}-{month}"] = number
        return out
    return {}


def fetch_psa_grdp() -> dict[str, float]:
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
        query.append({"code": year["code"], "selection": {"filter": "item", "values": year["values"][-3:]}})
    payload = _pxweb_query(PSA_GRDP, query)
    levels: dict[tuple[str, str], float] = {}
    names = {}
    if region:
        names = dict(zip(region["values"], region["valueTexts"]))
    for row in payload.get("data", []):
        keys = row.get("key") or []
        try:
            value = float((row.get("values") or [None])[0])
        except (TypeError, ValueError):
            continue
        year_key = next((k for k in keys if str(k).isdigit() and len(str(k)) == 4), None)
        region_key = next((k for k in keys if k in names), None)
        if year_key and region_key:
            levels[(names[region_key], year_key)] = value
    latest = max((year for _, year in levels), default=None)
    if latest is None:
        return {}
    previous = str(int(latest) - 1)
    growth = {}
    for (name, year), value in levels.items():
        if year != latest:
            continue
        prior = levels.get((name, previous))
        if prior:
            growth[_clean_region(name)] = round((value / prior - 1.0) * 100.0, 3)
    return growth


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
    dest.write_bytes(_get(BSP_RPPI_XLS, timeout=60))
    return dest


def sync(out: Path = DEFAULT_OUT) -> dict:
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    report = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ok": [], "failed": []}

    try:
        gdp = fetch_world_bank_gdp()
        if gdp:
            sample["gdp_growth"] = {**sample.get("gdp_growth", {}), **gdp}
            sample.setdefault("publications", {}).setdefault("gdp", {})["published"] = report["fetched_at"][:10]
            report["ok"].append("world_bank_gdp")
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError) as exc:
        report["failed"].append({"source": "world_bank_gdp", "error": str(exc)})

    try:
        cpi = fetch_psa_cpi()
        if cpi:
            sample.setdefault("cpi", {}).setdefault("national", {}).update(cpi)
            sample.setdefault("publications", {}).setdefault("cpi", {})["published"] = report["fetched_at"][:10]
            report["ok"].append("psa_cpi")
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
        report["failed"].append({"source": "psa_cpi", "error": str(exc)})

    try:
        grdp = fetch_psa_grdp()
        if grdp:
            sample.setdefault("grdp_growth", {}).update(grdp)
            sample.setdefault("publications", {}).setdefault("grdp", {})["published"] = report["fetched_at"][:10]
            report["ok"].append("psa_grdp")
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
        report["failed"].append({"source": "psa_grdp", "error": str(exc)})

    workbook = ROOT / "data" / "rppi.xls"
    try:
        fetch_bsp_rppi_workbook(workbook)
        report["ok"].append("bsp_rppi_download")
        report["rppi_workbook"] = str(workbook)
        report["rppi_note"] = (
            "The official BSP workbook was saved. Parse it into rppi.NCR and rppi.AONCR "
            "year-on-year rates, then delete the workbook if you do not need the raw file."
        )
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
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
