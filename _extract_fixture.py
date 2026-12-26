import sqlite3
from pathlib import Path

p = Path(r"C:\Users\jonel\OneDrive\Desktop\Jonel_Projects\SmartLand\ai-microservice\data\bir_zonal.sqlite")
c = sqlite3.connect(p)
print("tables", c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())
print("meta", c.execute("SELECT * FROM meta").fetchall())
print("count", c.execute("SELECT COUNT(*) FROM zonal").fetchone())
print("cols", [d[1] for d in c.execute("PRAGMA table_info(zonal)")])
print("munis", c.execute("SELECT DISTINCT municipality FROM zonal").fetchall())
print("null brgy", c.execute("SELECT COUNT(*) FROM zonal WHERE barangay IS NULL OR barangay=''").fetchone())
print("--- poblacion ---")
for row in c.execute(
    "SELECT municipality, barangay, zone_label, street, vicinity, classification, land_group, value, do_ref, rdo, source_url, region, province, is_city, area_source "
    "FROM zonal WHERE municipality LIKE '%Cabadbaran%' AND zone_label LIKE '%POBLACION%' LIMIT 20"
):
    print(row)
print("--- butuan ambago ---")
for row in c.execute(
    "SELECT municipality, barangay, zone_label, street, vicinity, classification, land_group, value, do_ref "
    "FROM zonal WHERE municipality LIKE '%Butuan%' AND (barangay LIKE '%Ambago%' OR zone_label LIKE '%AGAO%') LIMIT 15"
):
    print(row)
print("--- curato ---")
for row in c.execute(
    "SELECT municipality, barangay, zone_label, street, vicinity, classification, land_group, value "
    "FROM zonal WHERE street LIKE '%CURATO%' LIMIT 10"
):
    print(row)
print("python ok")
