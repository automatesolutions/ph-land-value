"""Pydantic request and response models for the valuation API."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

MatchTier = Literal["street", "barangay", "zone_label", "municipality", "static_fallback"]
LandClass = str


class EstimateRequest(BaseModel):
    municipality: str | None = Field(default=None, max_length=120)
    barangay: str | None = Field(default=None, max_length=120)
    street: str | None = Field(default=None, max_length=200)
    province: str | None = Field(default=None, max_length=120)
    land_class: str = Field(default="residential", max_length=40)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    area_sqm: float | None = Field(default=None, gt=0)
    as_of: date | None = None
    site_multiplier: float | None = Field(default=None, ge=0.75, le=1.30)
    is_center: bool = False

    @field_validator("municipality", "barangay", "street", "province", "land_class")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        return text or None


class ZonalLookupQuery(BaseModel):
    municipality: str = Field(min_length=1, max_length=120)
    barangay: str | None = Field(default=None, max_length=120)
    street: str | None = Field(default=None, max_length=200)
    province: str | None = Field(default=None, max_length=120)
    land_class: str = Field(default="residential", max_length=40)


class BirMatch(BaseModel):
    municipality: str
    province: str
    region: str | None = None
    area: str | None = None
    classification: str | None = None
    land_group: str
    rows: int
    rdo: str | None = None
    source_url: str | None = None
    class_fallback: bool = False


class Multipliers(BaseModel):
    m_time: float | None = None
    m_econ: float | None = None
    m_gap: float | None = None
    m_gap_range: list[float] | None = None
    m_gap_kind: str | None = None
    m_site: float = 1.0
    distance_keep: float | None = None


class Comparable(BaseModel):
    name: str
    province: str
    lat: float
    lon: float
    distance_km: float
    price_low: float
    price_high: float
    kept: bool = True


class EstimateResponse(BaseModel):
    method: str
    p10: float
    p50: float
    p90: float
    price_per_sqm: float
    total_php: float | None = None
    bir_zonal_floor: float | None = None
    bir_do_ref: str | None = None
    bir_do_year: int | None = None
    bir_match_tier: MatchTier
    bir_match: BirMatch | None = None
    multipliers: Multipliers
    confidence_score: int = Field(ge=0, le=100)
    confidence: Literal["high", "medium", "low"]
    comps: list[Comparable] = Field(default_factory=list)
    as_of: date
    notes: list[str] = Field(default_factory=list)


class ZonalLookupResponse(BaseModel):
    found: bool
    value_php_per_sqm: float | None = None
    match_tier: MatchTier | None = None
    do_ref: str | None = None
    do_year: int | None = None
    match: BirMatch | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    bir_index: bool
    bir_rows: int
    bir_source: str | None = None
    macro_loaded: bool
    fallback_cities: int
    pro_extension: bool = False
