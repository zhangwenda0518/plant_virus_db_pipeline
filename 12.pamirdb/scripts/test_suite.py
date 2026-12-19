"""
PAmiRDB Comprehensive Test Suite.
Tests all API endpoints and verifies PAmiRDB-specific features.
"""
import urllib.request
import json
import sqlite3
import sys
from pathlib import Path

BASE = "http://localhost:8000"
DB_PATH = Path(__file__).resolve().parent.parent / "data" / "pamirdb.sqlite"
passed = 0
failed = 0

def api(path):
    r = urllib.request.urlopen(BASE + path, timeout=10)
    return json.loads(r.read())

def db_one(sql, params=()):
    """Read-only expectation lookup against the local PAmiRDB SQLite DB."""
    if not DB_PATH.exists():
        return None
    try:
        conn = sqlite3.connect(str(DB_PATH), timeout=5)
        try:
            row = conn.execute(sql, params).fetchone()
            return row[0] if row else None
        finally:
            conn.close()
    except Exception:
        return None

def db_has_table(name):
    return db_one(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ) == 1

def predictions_count():
    if db_has_table("predictions_v7"):
        n = db_one("SELECT COUNT(*) FROM predictions_v7")
        if n is not None:
            return n
    if db_has_table("predictions"):
        return db_one("SELECT COUNT(*) FROM predictions")
    return None

def v7_count(where="", params=()):
    if not db_has_table("predictions_v7"):
        return None
    sql = "SELECT COUNT(*) FROM predictions_v7"
    if where:
        sql += " WHERE " + where
    return db_one(sql, params)

def test(name, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  -- {detail}")

print("=" * 60)
print("  PAmiRDB Test Suite")
print("  Satish et al. (2019) Scientific Reports 9:4627")
print("=" * 60)

# ── Test 1: Server health ──────────────────────────────────────────
print("\n--- Test 1: Server Health ---")
try:
    r = urllib.request.urlopen(BASE + "/", timeout=5)
    test("Homepage loads", r.status == 200)
except Exception as e:
    test("Homepage loads", False, str(e))

try:
    d = api("/api/stats")
    test("Stats endpoint", "total_mirnas" in d, str(d.keys()))
except Exception as e:
    test("Stats endpoint", False, str(e))

# ── Test 2: Database contents ──────────────────────────────────────
print("\n--- Test 2: Database Contents ---")
d = api("/api/stats")
test("miRNA count > 100", d['total_mirnas'] >= 100, f"got {d['total_mirnas']}")
test("Virus count >= 10", d['total_viruses'] >= 10, f"got {d['total_viruses']}")
test("Predictions > 0", d['total_predictions'] > 0, f"got {d['total_predictions']}")
test("7 plant species", len(d['species_distribution']) == 7, 
     f"got {len(d['species_distribution'])}: {list(d['species_distribution'].keys())}")
expected_families = db_one("SELECT COUNT(DISTINCT family) FROM viruses WHERE family != ''")
family_count = len(d['virus_family_distribution'])
family_ok = family_count >= 2 and (expected_families is None or family_count == expected_families)
test("Virus families match database", family_ok,
     f"got {family_count}, expected {expected_families}")
expected_virus_rows = db_one("SELECT COUNT(*) FROM viruses")
if expected_virus_rows is not None:
    family_sum = sum(d['virus_family_distribution'].values())
    test("Virus family distribution covers all viruses", family_sum == expected_virus_rows,
         f"sum={family_sum}, expected {expected_virus_rows}")

# ── Test 3: miRNA listing ──────────────────────────────────────────
print("\n--- Test 3: miRNA Listing ---")
d = api("/api/mirnas")
test("miRNA list returns", len(d['mirnas']) > 0)

# Test species filtering
for code in ['ath', 'osa', 'sly', 'zma']:
    d = api(f"/api/mirnas?species={code}")
    test(f"Filter by species {code}", len(d['mirnas']) > 0, f"got {len(d['mirnas'])}")

# ── Test 4: Virus listing ──────────────────────────────────────────
print("\n--- Test 4: Virus Listing ---")
expected_virus_count = db_one("SELECT COUNT(*) FROM viruses")
d = api("/api/viruses")
expected_page = min(d['total'], 100)
list_ok = d['total'] > 0 and len(d['viruses']) == expected_page
if expected_virus_count is not None:
    list_ok = list_ok and d['total'] == expected_virus_count
test("Virus list returns", list_ok,
     f"got total={d['total']} page={len(d['viruses'])} expected_total={expected_virus_count}")

for fam in ('geminiviridae', 'potyviridae'):
    d = api(f"/api/viruses?family={fam}&limit=500")
    expected = db_one("SELECT COUNT(*) FROM viruses WHERE family=?", (fam,))
    fam_ok = (d['total'] > 0 and len(d['viruses']) == min(d['total'], 500)
              and all(v['family'] == fam for v in d['viruses']))
    if expected is not None:
        fam_ok = fam_ok and d['total'] == expected
    test(f"Filter {fam}", fam_ok,
         f"got total={d['total']} listed={len(d['viruses'])} expected={expected}")

# ── Test 5: Search API ─────────────────────────────────────────────
print("\n--- Test 5: Search API ---")

# Full search
d = api("/api/search")
expected_predictions = predictions_count()
full_ok = d['total'] > 0 and len(d['results']) == min(d['total'], 100)
if expected_predictions is not None:
    full_ok = full_ok and d['total'] == expected_predictions
test("Full search returns all predictions", full_ok,
     f"got {d['total']} expected={expected_predictions} page={len(d['results'])}")

# Virus family filter
for fam in ('geminiviridae', 'potyviridae'):
    d = api(f"/api/search?virus_family={fam}")
    expected = v7_count("target_virus_family=?", (fam,))
    fam_ok = d['total'] > 0 and all(r['virus_family'] == fam for r in d['results'])
    if expected is not None:
        fam_ok = fam_ok and d['total'] == expected
    test(f"Family filter ({fam})", fam_ok, f"got {d['total']} expected={expected}")

# Plant species filter
d = api("/api/search?plant_species=ath")
test("Species filter (A. thaliana)", d['total'] > 0, f"got {d['total']}")

d = api("/api/search?plant_species=osa")
test("Species filter (O. sativa)", d['total'] > 0, f"got {d['total']}")

# Energy threshold
d = api("/api/search?max_energy=-25")
expected = v7_count("best_energy <= ?", (-25.0,))
test("Energy filter (<=-25)", d['total'] > 0 and (expected is None or d['total'] == expected),
     f"got {d['total']} expected={expected}")
for r in d['results']:
    if r['energy'] > -25:
        test("Energy filter (all <= -25)", False, f"{r['mirna_id']} energy={r['energy']}")
        break
else:
    test("Energy filter (all <= -25)", True)

d = api("/api/search?max_energy=-30")
expected = v7_count("best_energy <= ?", (-30.0,))
test("Energy filter (<=-30)", d['total'] > 0 and (expected is None or d['total'] == expected),
     f"got {d['total']} expected={expected}")

# Specific miRNA
d = api("/api/search?mirna_id=ath-miR408-5p")
test("Specific miRNA (ath-miR408-5p)",
     d['total'] > 0 and all('ath-miR408-5p' in r['mirna_id'] for r in d['results']),
     f"got {d['total']}")

# Specific virus
d = api("/api/search?virus_id=TYLCV-IR")
test("Specific virus (TYLCV-IR)",
     d['total'] > 0 and all(r['virus_id'] == 'TYLCV-IR' for r in d['results']),
     f"got {d['total']}")

# Combined filters
d = api("/api/search?virus_family=geminiviridae&max_energy=-25&plant_species=ath")
test("Combined filters (gemini+energy+ath)",
     d['total'] > 0 and all(r['virus_family'] == 'geminiviridae' and r['energy'] <= -25
                            for r in d['results']),
     f"got {d['total']}")

# ── Test 6: PAmiRDB-specific criteria ──────────────────────────────
print("\n--- Test 6: PAmiRDB Filter Criteria ---")
d = api("/api/search")

# All results must have seed region perfect (positions 2-8)
all_seed_ok = all(r['seed_perfect'] for r in d['results'])
test("All results: seed region perfect", all_seed_ok)

# All results must have <= 4 mismatches
all_mm_ok = all(r['num_mismatches'] <= 4 for r in d['results'])
test("All results: <= 4 mismatches", all_mm_ok)

# All results must have energy <= -20
all_energy_ok = all(r['energy'] <= -20 for r in d['results'])
test("All results: energy <= -20 kcal/mol", all_energy_ok)

# Energy range
energies = [r['energy'] for r in d['results']]
test("Energy min <= -30", min(energies) <= -30, f"min={min(energies):.1f}")

# Identity check
for r in d['results']:
    if r['identity'] < 0 or r['identity'] > 100:
        test("Identity in [0,100]", False, f"{r['mirna_id']} identity={r['identity']}")
        break
else:
    test("Identity in [0,100]", True)

# ── Test 7: Virus-host relationships ───────────────────────────────
print("\n--- Test 7: Virus-Host Data ---")
d = api("/api/virus-hosts")
expected_hosts = db_one("SELECT COUNT(*) FROM virus_hosts")
host_ok = d['total'] > 0 and (expected_hosts is None or d['total'] == expected_hosts)
test("Virus-host data returns", host_ok,
     f"got {d['total']} expected={expected_hosts}")

d = api("/api/virus-hosts?virus_id=TYLCV-IR")
expected_tylcv = db_one("SELECT COUNT(*) FROM virus_hosts WHERE virus_id=?", ("TYLCV-IR",))
tylcv_ok = d['total'] >= 2 and (expected_tylcv is None or d['total'] == expected_tylcv)
test("TYLCV-IR has hosts", tylcv_ok, f"got {d['total']} expected={expected_tylcv}")

d = api("/api/virus-hosts?virus_id=PVY")
expected_pvy = db_one("SELECT COUNT(*) FROM virus_hosts WHERE virus_id=?", ("PVY",))
pvy_ok = d['total'] >= 3 and (expected_pvy is None or d['total'] == expected_pvy)
test("PVY has hosts", pvy_ok, f"got {d['total']} expected={expected_pvy}")

# ── Test 8: Alignment quality ──────────────────────────────────────
print("\n--- Test 8: Alignment Quality ---")
d = api("/api/search?max_energy=-30")
for r in d['results'][:3]:
    has_alignment = 'alignment' in r and len(r.get('alignment', '')) > 10
    test(f"Alignment present ({r['mirna_id'][:20]})", has_alignment)

# ── Summary ────────────────────────────────────────────────────────
print("\n" + "=" * 60)
total = passed + failed
print(f"  Results: {passed}/{total} passed, {failed} failed")
if failed == 0:
    print("  ALL TESTS PASSED!")
else:
    print(f"  {failed} TEST(S) FAILED!")
print("=" * 60)

sys.exit(0 if failed == 0 else 1)
