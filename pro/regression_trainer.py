"""Optional log-linear Ridge / Huber calibration for enterprise closed sales.

The trainer fits:

    log(sale_php_per_sqm) = b0 + b1 * log(engine_p50) + b2 * residential + ...

Ridge is the default. Huber down-weights large residuals. The fitted
coefficients are written as JSON. The MIT core does not load them unless a
caller applies the calibration after `estimate()`.

CSV columns:
    sale_php, area_sqm, municipality, barangay, street, province, land_class,
    lat, lon, sale_date

    python -m pro.regression_trainer --csv closed_sales.csv --out calibration.json
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from datetime import date
from pathlib import Path

from core.pricing import estimate

GROUPS = ("residential", "commercial", "agricultural", "industrial", "other")


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    n = len(vector)
    aug = [row[:] + [vector[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(aug[r][col]))
        aug[col], aug[pivot] = aug[pivot], aug[col]
        if abs(aug[col][col]) < 1e-12:
            raise ValueError("singular matrix")
        scale = aug[col][col]
        for j in range(col, n + 1):
            aug[col][j] /= scale
        for row in range(n):
            if row == col:
                continue
            factor = aug[row][col]
            for j in range(col, n + 1):
                aug[row][j] -= factor * aug[col][j]
    return [aug[i][n] for i in range(n)]


def ridge(features: list[list[float]], target: list[float], l2: float = 1.0, weights: list[float] | None = None) -> list[float]:
    n = len(features[0])
    w = weights or [1.0] * len(features)
    xtx = [[0.0] * n for _ in range(n)]
    xty = [0.0] * n
    for row, y, wi in zip(features, target, w):
        for i in range(n):
            xty[i] += wi * row[i] * y
            for j in range(n):
                xtx[i][j] += wi * row[i] * row[j]
    for i in range(1, n):
        xtx[i][i] += l2
    return _solve(xtx, xty)


def huber(features: list[list[float]], target: list[float], l2: float = 1.0, delta: float = 1.35, steps: int = 20) -> list[float]:
    coef = ridge(features, target, l2=l2)
    for _ in range(steps):
        weights = []
        for row, y in zip(features, target):
            pred = sum(c * x for c, x in zip(coef, row))
            resid = abs(y - pred)
            weights.append(1.0 if resid <= delta else delta / resid)
        coef = ridge(features, target, l2=l2, weights=weights)
    return coef


def _group(land_class: str | None) -> str:
    text = (land_class or "residential").strip().lower()
    if text in GROUPS:
        return text
    if text.startswith("rr"):
        return "residential"
    if text.startswith("cr"):
        return "commercial"
    if text.startswith("a"):
        return "agricultural"
    if text.startswith("i"):
        return "industrial"
    return "other"


def row_features(record: dict) -> tuple[list[float], float] | None:
    try:
        sale = float(record["sale_php"])
        area = float(record["area_sqm"])
    except (KeyError, TypeError, ValueError):
        return None
    if sale <= 0 or area <= 0:
        return None
    as_of = None
    if record.get("sale_date"):
        as_of = date.fromisoformat(record["sale_date"][:10])
    result = estimate(
        municipality=record.get("municipality"),
        barangay=record.get("barangay"),
        street=record.get("street"),
        province=record.get("province"),
        land_class=record.get("land_class"),
        lat=float(record["lat"]) if record.get("lat") else None,
        lon=float(record["lon"]) if record.get("lon") else None,
        as_of=as_of,
    )
    if result["p50"] <= 0:
        return None
    group = _group(record.get("land_class"))
    features = [1.0, math.log(result["p50"])]
    features.extend(1.0 if group == name else 0.0 for name in GROUPS[:-1])
    return features, math.log(sale / area)


def train(csv_path: Path, method: str = "ridge", l2: float = 1.0) -> dict:
    features: list[list[float]] = []
    target: list[float] = []
    with csv_path.open(newline="", encoding="utf-8") as handle:
        for record in csv.DictReader(handle):
            packed = row_features(record)
            if packed is None:
                continue
            features.append(packed[0])
            target.append(packed[1])
    if len(features) < 6:
        raise SystemExit("Need at least 6 usable closed-sale rows.")
    coef = huber(features, target, l2=l2) if method == "huber" else ridge(features, target, l2=l2)
    names = ["intercept", "log_engine_p50", *[f"group_{name}" for name in GROUPS[:-1]]]
    return {
        "method": method,
        "l2": l2,
        "n": len(features),
        "coefficients": dict(zip(names, [round(c, 6) for c in coef])),
        "formula": "log(calibrated_php_per_sqm) = intercept + log_engine_p50 * log(engine_p50) + group dummies",
    }


def apply_calibration(engine_p50: float, land_class: str | None, model: dict) -> float:
    coef = model["coefficients"]
    group = _group(land_class)
    log_price = coef["intercept"] + coef["log_engine_p50"] * math.log(engine_p50)
    key = f"group_{group}"
    if key in coef:
        log_price += coef[key]
    return math.exp(log_price)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--method", choices=("ridge", "huber"), default="ridge")
    parser.add_argument("--l2", type=float, default=1.0)
    parser.add_argument("--out", type=Path, default=Path("calibration.json"))
    args = parser.parse_args()
    model = train(args.csv, method=args.method, l2=args.l2)
    args.out.write_text(json.dumps(model, indent=2), encoding="utf-8")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
