"""FastAPI service for deterministic Philippine land valuation."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse

from core import __version__
from core.bir_adapter import bir_index
from core.extensions import pro_available
from core.pricing import LOCALITIES, estimate, load_macro
from core.schemas import (
    EstimateRequest,
    EstimateResponse,
    HealthResponse,
    ZonalLookupResponse,
)

app = FastAPI(
    title="ph-land-value",
    version=__version__,
    description="Deterministic Philippine land valuation from BIR zonal values and official macro indices.",
)


@app.get("/v1/health", response_model=HealthResponse)
def health() -> HealthResponse:
    index = bir_index()
    macro = load_macro()
    ready = index.available and macro is not None
    return HealthResponse(
        status="ok" if ready else "degraded",
        version=__version__,
        bir_index=index.available,
        bir_rows=index.row_count,
        bir_source=index.source,
        macro_loaded=macro is not None,
        fallback_cities=len(LOCALITIES),
        pro_extension=pro_available(),
    )


@app.get("/v1/zonal/lookup", response_model=ZonalLookupResponse)
def zonal_lookup(
    municipality: str = Query(..., min_length=1),
    barangay: str | None = None,
    street: str | None = None,
    province: str | None = None,
    land_class: str = "residential",
) -> ZonalLookupResponse:
    hit = bir_index().lookup(municipality, barangay, street, province, land_class)
    if hit is None:
        return ZonalLookupResponse(found=False)
    return ZonalLookupResponse(
        found=True,
        value_php_per_sqm=hit["value"],
        match_tier=hit["tier"],
        do_ref=hit["do_ref"],
        do_year=hit["do_year"] if hit.get("do_year_parsed") else None,
        match={
            "municipality": hit["municipality"],
            "province": hit["province"],
            "region": hit["region"],
            "area": hit["area"],
            "classification": hit["classification"],
            "land_group": hit["land_group"],
            "rows": hit["rows"],
            "rdo": hit["rdo"],
            "source_url": hit["source_url"],
            "class_fallback": hit["class_fallback"],
        },
    )


@app.post("/v1/estimate", response_model=EstimateResponse)
def post_estimate(body: EstimateRequest) -> EstimateResponse | JSONResponse:
    try:
        result = estimate(
            municipality=body.municipality,
            barangay=body.barangay,
            street=body.street,
            province=body.province,
            land_class=body.land_class,
            lat=body.lat,
            lon=body.lon,
            area_sqm=body.area_sqm,
            as_of=body.as_of,
            site_multiplier=body.site_multiplier,
            is_center=body.is_center,
        )
        return EstimateResponse.model_validate(result)
    except Exception:  # never 500 on a valuation request
        logging.getLogger(__name__).exception("Estimate failed; returning fallback price")
        fallback = estimate(lat=body.lat, lon=body.lon, as_of=body.as_of, is_center=body.is_center)
        fallback["notes"] = ["Valuation recovered from an internal error. The fallback price is shown."]
        return EstimateResponse.model_validate(fallback)


def run() -> None:
    import uvicorn

    uvicorn.run("core.api:app", host="127.0.0.1", port=8080, reload=False)
