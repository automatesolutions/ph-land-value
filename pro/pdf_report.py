"""White-label auditable PDF valuation certificate.

Uses only the Python standard library. The certificate cites the BIR
Department Order, the multipliers, p10/p50/p90, and the confidence score.

    python -m pro.pdf_report --municipality Cabadbaran --barangay "Poblacion 3" --out cabadbaran.pdf
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from core.pricing import estimate


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _pdf(lines: list[str], title: str) -> bytes:
    content_lines = ["BT", "/F1 16 Tf", "50 780 Td", f"({_escape(title)}) Tj", "/F1 10 Tf", "0 -24 Td"]
    for line in lines:
        content_lines.append(f"({_escape(line)}) Tj")
        content_lines.append("0 -14 Td")
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{index} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def certificate_lines(result: dict, brand: str, lot: dict) -> list[str]:
    match = result.get("bir_match") or {}
    multipliers = result.get("multipliers") or {}
    lines = [
        f"Prepared by: {brand}",
        f"Date: {result.get('as_of')}",
        f"Municipality: {lot.get('municipality') or '-'}",
        f"Barangay: {lot.get('barangay') or '-'}",
        f"Street: {lot.get('street') or '-'}",
        f"Land class: {lot.get('land_class') or 'residential'}",
        "",
        f"Method: {result['method']}",
        f"BIR zonal floor: {result.get('bir_zonal_floor')}",
        f"BIR Department Order: {result.get('bir_do_ref')} ({result.get('bir_do_year')})",
        f"Match tier: {result.get('bir_match_tier')}",
        f"RDO: {match.get('rdo') or '-'}",
        f"Source: {match.get('source_url') or '-'}",
        "",
        f"M_time: {multipliers.get('m_time')}",
        f"M_econ: {multipliers.get('m_econ')}",
        f"M_gap: {multipliers.get('m_gap')} {multipliers.get('m_gap_range')}",
        f"M_site: {multipliers.get('m_site')}",
        "",
        f"p10: PHP {result['p10']:,.0f} / sqm",
        f"p50: PHP {result['p50']:,.0f} / sqm",
        f"p90: PHP {result['p90']:,.0f} / sqm",
        f"Confidence: {result['confidence_score']} / 100 ({result['confidence']})",
        "",
        "This certificate is an auditable estimate. It is not a BIR ruling,",
        "a licensed appraisal, or a tax assessment. Check the current",
        "Department Order on bir.gov.ph before any filing.",
    ]
    return lines


def write_certificate(path: Path, result: dict, brand: str = "ph-land-value", lot: dict | None = None) -> Path:
    payload = _pdf(certificate_lines(result, brand, lot or {}), f"{brand} Valuation Certificate")
    path.write_bytes(payload)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--municipality", required=True)
    parser.add_argument("--barangay")
    parser.add_argument("--street")
    parser.add_argument("--province")
    parser.add_argument("--land-class", default="residential")
    parser.add_argument("--lat", type=float)
    parser.add_argument("--lon", type=float)
    parser.add_argument("--brand", default="ph-land-value")
    parser.add_argument("--out", type=Path, default=Path("valuation_certificate.pdf"))
    args = parser.parse_args()
    lot = {
        "municipality": args.municipality,
        "barangay": args.barangay,
        "street": args.street,
        "province": args.province,
        "land_class": args.land_class,
    }
    result = estimate(
        municipality=args.municipality,
        barangay=args.barangay,
        street=args.street,
        province=args.province,
        land_class=args.land_class,
        lat=args.lat,
        lon=args.lon,
        as_of=date.today(),
    )
    write_certificate(args.out, result, brand=args.brand, lot=lot)
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
