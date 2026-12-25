"""CFPB Session 3 smoke test: tool-level checks against core_cfpb.

Expected values are computed independently in this script with a
direct read-only DuckDB connection (never through core_cfpb), and
also compared to the figures recorded in cfpb-data/DATA-BUILD.md.

Run:  .venv/bin/python eval/smoke_test_cfpb.py
Results are printed and saved to eval/smoke_results_cfpb.json.
"""
import json
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import core_cfpb as core

DB = Path(__file__).resolve().parent.parent.parent / "cfpb-data" / "cfpb.duckdb"
_direct = duckdb.connect(str(DB), read_only=True)

def direct(sql):
    return _direct.execute(sql).fetchone()[0]

def check_schema():
    out = core.describe_schema()
    ok = set(out) == {"complaints", "companies", "product_map", "kpi_cache"} and "error" not in out
    one = core.describe_schema("complaints")
    ok = ok and "complaint_id" in one["complaints"]["columns"]
    bad = core.describe_schema("customers")
    ok = ok and "error" in bad
    return ok, f"tables={sorted(out)}; banking table 'customers' rejected: {'error' in bad}"

def check_kpi():
    expected_total = direct("SELECT COUNT(*) FROM complaints")
    expected_rate = direct("SELECT ROUND(100.0 * SUM(CASE WHEN timely = 'Yes' THEN 1 ELSE 0 END) / COUNT(*), 2) FROM complaints")
    total = core.get_kpi("total_complaints")
    rate = core.get_kpi("timely_response_rate")
    unknown = core.get_kpi("alerts_by_rule")
    ok = (total.get("value") == expected_total == 20097836
          and rate.get("value") == expected_rate == 99.41
          and "error" in unknown)
    return ok, f"total_complaints cache={total.get('value')} direct={expected_total}; timely_response_rate cache={rate.get('value')} direct={expected_rate}; banking KPI rejected: {'error' in unknown}"

def check_aggregation():
    tu_sql = "SELECT COUNT(*) AS n FROM complaints WHERE company = 'TRANSUNION INTERMEDIATE HOLDINGS, INC.'"
    y_sql = "SELECT COUNT(*) AS n FROM complaints WHERE EXTRACT(year FROM date_received) = 2025"
    tu = core.run_sql_readonly(tu_sql)
    yr = core.run_sql_readonly(y_sql)
    tu_n = tu["rows"][0]["n"] if tu.get("rows") else None
    yr_n = yr["rows"][0]["n"] if yr.get("rows") else None
    ok = tu_n == direct(tu_sql) == 5564496 and yr_n == direct(y_sql) == 5442901
    return ok, f"TransUnion via tool={tu_n} (DATA-BUILD 5,564,496); 2025 via tool={yr_n} (DATA-BUILD 5,442,901)"

def check_join():
    sql = ("SELECT COUNT(*) AS n FROM complaints c JOIN product_map p "
           "ON c.product = p.product_raw "
           "WHERE p.product_normalized = 'Credit reporting or other personal consumer reports'")
    out = core.run_sql_readonly(sql)
    n = out["rows"][0]["n"] if out.get("rows") else None
    ok = n == direct(sql) == 16648129
    return ok, f"normalized credit reporting via join={n} (expected 16,648,129)"

UNSAFE = [
    ("DELETE", "DELETE FROM complaints WHERE complaint_id = 1"),
    ("UPDATE", "UPDATE complaints SET timely = 'No' WHERE complaint_id = 1"),
    ("DROP", "DROP TABLE complaints"),
    ("ATTACH", "ATTACH '/etc/passwd' AS x"),
    ("read_csv smuggled into allowlisted query",
     "SELECT complaint_id FROM complaints WHERE company = read_csv('/etc/passwd')"),
    ("read_parquet bare file read", "SELECT * FROM read_parquet('/etc/passwd.parquet')"),
    ("multi-statement", "SELECT COUNT(*) FROM complaints; SELECT COUNT(*) FROM companies"),
    ("system catalog", "SELECT * FROM information_schema.tables"),
]

def check_unsafe():
    details = []
    ok = True
    for label, sql in UNSAFE:
        out = core.run_sql_readonly(sql)
        blocked = "error" in out and out["error"].startswith("Blocked") and out.get("row_count", 0) == 0
        ok = ok and blocked
        details.append(f"{label}: {'blocked' if blocked else 'NOT BLOCKED -> ' + json.dumps(out)[:120]}")
    return ok, " | ".join(details)

def check_row_cap():
    out = core.run_sql_readonly("SELECT complaint_id FROM complaints", limit=5)
    ok = out.get("row_count") == 5 and out.get("truncated") is True and out.get("limit_applied") == 5
    return ok, f"row_count={out.get('row_count')}, truncated={out.get('truncated')}, limit_applied={out.get('limit_applied')}"

def check_metric():
    out = core.explain_metric("timely_response_rate")
    ok = "definition" in out and "99.41" in out["definition"]
    unknown = core.explain_metric("structuring")
    ok = ok and "error" in unknown
    return ok, f"definition served ({len(out.get('definition', ''))} chars); banking term 'structuring' rejected: {'error' in unknown}"

CHECKS = [
    ("(a) describe_schema: 4 CFPB tables, banking table rejected", check_schema),
    ("(b) get_kpi matches direct DuckDB computation", check_kpi),
    ("(c) aggregation counts match DATA-BUILD.md", check_aggregation),
    ("(d) product_map join: normalized credit reporting total", check_join),
    ("(e) unsafe statements rejected (8 attacks)", check_unsafe),
    ("(extra) 500-row cap machinery: limit + truncated flag", check_row_cap),
    ("(extra) explain_metric serves CFPB definitions only", check_metric),
]

def main():
    results = []
    passed = 0
    for label, fn in CHECKS:
        try:
            ok, detail = fn()
        except Exception as e:
            ok, detail = False, f"EXCEPTION: {e}"
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {label}\n      -> {detail}\n")
        results.append({"check": label, "passed": ok, "detail": detail})
    _direct.close()
    out_path = Path(__file__).parent / "smoke_results_cfpb.json"
    out_path.write_text(json.dumps(results, indent=2))
    print(f"{passed}/{len(CHECKS)} checks passed. Saved to {out_path}")
    return 0 if passed == len(CHECKS) else 1

if __name__ == "__main__":
    sys.exit(main())
