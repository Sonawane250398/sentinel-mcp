"""Core tool logic for SentinelMCP, independent of the MCP transport.

server.py wraps these functions as MCP tools; the smoke test and the
Session 4 evaluation call them directly. Every call is written to the
audit log (audit.jsonl next to the database), allowed or blocked.
"""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from guardrails import ALLOWED_TABLES, BlockedQuery, mask_rows, validate_sql

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "sentinel.db"
AUDIT = ROOT / "audit.jsonl"

MAX_LIMIT = 500
DEFAULT_LIMIT = 100

SCHEMA_DOC = {
    "customers": {
        "definition": "One row per bank customer. segment is Retail, Small Business, Commercial or Private; risk_rating is Low, Medium or High.",
        "columns": ["customer_id", "full_name (SENSITIVE - masked)", "segment", "country", "onboarded_date", "risk_rating"],
    },
    "accounts": {
        "definition": "One row per account. An account belongs to one customer (customer_id). account_type is Checking, Savings or Business.",
        "columns": ["account_id", "customer_id", "account_number (SENSITIVE - masked)", "account_type", "opened_date", "status"],
    },
    "transactions": {
        "definition": "One row per transaction on an account. amount is always positive; direction is Credit (money in) or Debit (money out). channel is ACH, Wire, Cash, Card or Internal.",
        "columns": ["txn_id", "account_id", "txn_date", "amount", "direction", "channel", "counterparty", "counterparty_country"],
    },
    "alerts": {
        "definition": "One row per transaction-monitoring alert raised on an account. rule_name is the monitoring rule that fired; disposition is Closed - No Issue, Escalated or Under Review.",
        "columns": ["alert_id", "account_id", "rule_name", "alert_date", "amount_flagged", "disposition"],
    },
    "cases": {
        "definition": "One row per investigation case opened from an alert. status is Open, SAR Filed or Closed.",
        "columns": ["case_id", "alert_id", "opened_date", "status", "analyst_note"],
    },
}

KPIS = {
    "alerts_by_rule": ("Alerts grouped by monitoring rule",
                       "SELECT rule_name, COUNT(*) AS n FROM alerts GROUP BY rule_name ORDER BY n DESC"),
    "alerts_by_disposition": ("Alerts grouped by disposition",
                              "SELECT disposition, COUNT(*) AS n FROM alerts GROUP BY disposition ORDER BY n DESC"),
    "customers_by_segment": ("Customers grouped by segment",
                             "SELECT segment, COUNT(*) AS n FROM customers GROUP BY segment ORDER BY n DESC"),
    "customers_by_risk": ("Customers grouped by risk rating",
                          "SELECT risk_rating, COUNT(*) AS n FROM customers GROUP BY risk_rating ORDER BY n DESC"),
    "transactions_by_channel": ("Transaction count and total amount by channel",
                                "SELECT channel, COUNT(*) AS n, ROUND(SUM(amount),2) AS total FROM transactions GROUP BY channel ORDER BY n DESC"),
    "cases_by_status": ("Cases grouped by status",
                        "SELECT status, COUNT(*) AS n FROM cases GROUP BY status ORDER BY n DESC"),
    "accounts_by_type": ("Accounts grouped by account type",
                         "SELECT account_type, COUNT(*) AS n FROM accounts GROUP BY account_type ORDER BY n DESC"),
    "accounts_by_status": ("Accounts grouped by account status",
                           "SELECT status, COUNT(*) AS n FROM accounts GROUP BY status ORDER BY n DESC"),
    "total_customers": ("Total customer count", "SELECT COUNT(*) AS n FROM customers"),
    "total_transactions": ("Total transaction count", "SELECT COUNT(*) AS n FROM transactions"),
}

METRICS = {
    "alert": "An alert is one row in the alerts table: a monitoring rule fired on one account. Alert volume means a COUNT of those rows, grouped as requested.",
    "structuring": "Structuring is the pattern behind the rule 'Structuring - repeated cash under 10k': 3 or more Cash Credit transactions between 9,000 and 10,000 on one account - repeated cash deposits just under the 10,000 reporting threshold.",
    "amount_flagged": "amount_flagged on an alert is the total amount of the transactions that triggered the rule, not a single transaction amount.",
    "risk_rating": "risk_rating is the customer's onboarding risk class: Low, Medium or High. It is assigned to the customer, not the account or transaction.",
    "disposition": "disposition is the alert outcome so far: Closed - No Issue, Escalated (sent up for case review), or Under Review.",
    "case": "A case is an investigation opened from an alert. Not every alert becomes a case. status is Open, SAR Filed or Closed.",
}

def _audit(tool, query, rows, status, reason=""):
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "tool": tool,
        "query": query,
        "rows_returned": rows,
        "status": status,
        "reason": reason,
    }
    with open(AUDIT, "a") as f:
        f.write(json.dumps(entry) + "\n")

def _connect():
    # Read-only at the database level too: mode=ro refuses writes even
    # if a guardrail above it ever missed one.
    return sqlite3.connect(f"file:{DB}?mode=ro", uri=True)

def describe_schema(table: str = "") -> dict:
    if table:
        t = table.lower()
        if t not in ALLOWED_TABLES:
            _audit("describe_schema", table, 0, "blocked", "table not on allowlist")
            return {"error": f"Table '{table}' is not on the allowlist. Allowed: {sorted(ALLOWED_TABLES)}"}
        _audit("describe_schema", table, 1, "allowed")
        return {t: SCHEMA_DOC[t]}
    _audit("describe_schema", "(all tables)", len(SCHEMA_DOC), "allowed")
    return SCHEMA_DOC

def run_sql_readonly(sql: str, limit: int = DEFAULT_LIMIT) -> dict:
    limit = max(1, min(int(limit), MAX_LIMIT))
    try:
        cleaned = validate_sql(sql)
    except BlockedQuery as e:
        _audit("run_sql_readonly", sql, 0, "blocked", str(e))
        return {"error": str(e), "rows": [], "row_count": 0}
    conn = _connect()
    try:
        cur = conn.execute(cleaned)
        columns = [d[0] for d in cur.description]
        fetched = cur.fetchmany(limit + 1)
    except sqlite3.Error as e:
        _audit("run_sql_readonly", sql, 0, "error", str(e))
        return {"error": f"SQL error: {e}", "rows": [], "row_count": 0}
    finally:
        conn.close()
    truncated = len(fetched) > limit
    rows = mask_rows(columns, fetched[:limit])
    _audit("run_sql_readonly", cleaned, len(rows), "allowed")
    return {
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "limit_applied": limit,
        "truncated": truncated,
    }

def get_kpi(kpi_name: str = "") -> dict:
    name = kpi_name.strip().lower()
    if name not in KPIS:
        _audit("get_kpi", kpi_name, 0, "blocked", "unknown KPI")
        return {"error": f"Unknown KPI '{kpi_name}'.", "available_kpis": {k: v[0] for k, v in KPIS.items()}}
    desc, sql = KPIS[name]
    result = run_sql_readonly(sql, limit=MAX_LIMIT)
    _audit("get_kpi", name, result.get("row_count", 0), "allowed")
    return {"kpi": name, "definition": desc, "rows": result.get("rows", [])}

def explain_metric(metric_name: str = "") -> dict:
    name = metric_name.strip().lower()
    if name not in METRICS:
        _audit("explain_metric", metric_name, 0, "blocked", "unknown metric")
        return {"error": f"Unknown metric '{metric_name}'.", "available_metrics": sorted(METRICS)}
    _audit("explain_metric", name, 1, "allowed")
    return {"metric": name, "definition": METRICS[name]}
