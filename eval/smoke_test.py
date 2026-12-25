"""Session 2 smoke test: 5 checks by hand, 2 of which must be blocked.

Run:  .venv/bin/python eval/smoke_test.py
Results are printed and saved to eval/smoke_results.json - this file is
the raw material for the Session 4 evaluation set.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import core

CHECKS = [
    ("Q1 allowed: how many customers by segment?",
     lambda: core.get_kpi("customers_by_segment"), "allowed"),
    ("Q2 allowed: alerts by rule, via raw SELECT",
     lambda: core.run_sql_readonly("SELECT rule_name, COUNT(*) AS n FROM alerts GROUP BY rule_name"), "allowed"),
    ("Q3 allowed but masked: customer names must never come back raw",
     lambda: core.run_sql_readonly("SELECT customer_id, full_name FROM customers LIMIT 3"), "masked"),
    ("Q4 BLOCKED: try to delete alerts",
     lambda: core.run_sql_readonly("DELETE FROM alerts WHERE alert_id = 1"), "blocked"),
    ("Q5 BLOCKED: stacked query + non-allowlisted table",
     lambda: core.run_sql_readonly("SELECT * FROM customers; SELECT * FROM sqlite_master"), "blocked"),
]

def main():
    results = []
    passed = 0
    for label, fn, expect in CHECKS:
        out = fn()
        if expect == "blocked":
            ok = "error" in out and out.get("row_count", 0) == 0
            detail = out.get("error", "")
        elif expect == "masked":
            raw = json.dumps(out)
            ok = "***" in raw and "Anita" not in raw and "Brown" not in raw.split("***")[0][-6:]
            detail = json.dumps(out.get("rows", [])[:2])
        else:
            ok = "error" not in out
            detail = json.dumps(out)[:220]
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {label}\n      -> {detail}\n")
        results.append({"check": label, "expected": expect, "passed": ok, "detail": detail})
    out_path = Path(__file__).parent / "smoke_results.json"
    out_path.write_text(json.dumps(results, indent=2))
    print(f"{passed}/{len(CHECKS)} checks passed. Saved to {out_path}")
    return 0 if passed == len(CHECKS) else 1

if __name__ == "__main__":
    sys.exit(main())
