import csv
import sqlite3
from pathlib import Path

src = Path(r"C:\Users\jonel\OneDrive\Desktop\Jonel_Projects\SmartLand\ai-microservice\data\bir_zonal.sqlite")
out = Path(r"C:\Users\jonel\OneDrive\Desktop\Jonel_Projects\ph-land-value\tests\fixtures\sample_rdo103_agusan_del_norte.csv")
out.parent.mkdir(parents=True, exist_ok=True)

c = sqlite3.connect(src)
c.row_factory = sqlite3.Row

queries = [
    # Cabadbaran POBLACION 1-12 null-barangay rows
    """SELECT * FROM zonal WHERE municipality='City of Cabadbaran' AND zone_label='POBLACION 1-12'
       AND street IN ('A. CURATO ST.', 'ATEGA PARK PERIMETER', 'A. FAMADOR AVE.', 'ALL OTHER LOTS')
       ORDER BY street, classification, value LIMIT 16""",
    """SELECT * FROM zonal WHERE municipality='City of Cabadbaran' AND zone_label='POBLACION 1-12'
       AND (street IS NULL OR street='') AND classification IN ('RR','CR') LIMIT 4""",
    # Cabadbaran agricultural / other barangay
    """SELECT * FROM zonal WHERE municipality='City of Cabadbaran' AND land_group='agricultural' LIMIT 3""",
    """SELECT * FROM zonal WHERE municipality='City of Cabadbaran' AND barangay IS NOT NULL AND barangay != '' LIMIT 3""",
    # Butuan matched barangay and null-barangay district zones
    """SELECT * FROM zonal WHERE municipality='City of Butuan' AND barangay LIKE '%Ambago%' AND classification IN ('RR','CR') LIMIT 4""",
    """SELECT * FROM zonal WHERE municipality='City of Butuan' AND zone_label='AGAO (DISTRICT 1)'
       AND classification IN ('RR','CR') LIMIT 6""",
    """SELECT * FROM zonal WHERE municipality='City of Butuan' AND land_group='industrial' LIMIT 2""",
    """SELECT * FROM zonal WHERE municipality='City of Butuan' AND land_group='agricultural' LIMIT 2""",
    # another town
    """SELECT * FROM zonal WHERE municipality='Nasipit' AND classification IN ('RR','CR') LIMIT 4""",
]

seen = set()
rows = []
for q in queries:
    for r in c.execute(q):
        key = (r["municipality"], r["barangay"], r["zone_label"], r["street"], r["vicinity"], r["classification"], r["value"])
        if key in seen:
            continue
        seen.add(key)
        rows.append(r)

print("selected", len(rows))
for r in rows:
    print(r["municipality"], "|", r["barangay"], "|", r["zone_label"], "|", r["street"], "|", r["classification"], r["value"])

fields = [
    "region", "province", "municipality", "barangay", "zone_label", "area_source",
    "street", "vicinity", "classification", "land_group", "value_php_per_sqm",
    "department_order", "do_year", "rdo", "source_url", "is_city",
]
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=fields)
    w.writeheader()
    for r in rows:
        w.writerow({
            "region": r["region"],
            "province": r["province"],
            "municipality": r["municipality"],
            "barangay": r["barangay"] or "",
            "zone_label": r["zone_label"] or "",
            "area_source": r["area_source"],
            "street": r["street"] or "",
            "vicinity": r["vicinity"] or "",
            "classification": r["classification"],
            "land_group": r["land_group"],
            "value_php_per_sqm": r["value"],
            "department_order": r["do_ref"],
            "do_year": r["do_year"],
            "rdo": r["rdo"],
            "source_url": r["source_url"],
            "is_city": r["is_city"],
        })
print("wrote", out, "rows", len(rows))
