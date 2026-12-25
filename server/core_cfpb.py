"""Core tool logic for the CFPB build of SentinelMCP (Session 3).

Parallel to core.py, same design, different dataset: the real CFPB
Consumer Complaint Database (20,097,836 complaints, vintage pinned
Dec 25, 2026 - see cfpb-data/VINTAGE.md) in a DuckDB file, opened
read-only. server_cfpb.py wraps these functions as MCP tools; the
smoke test calls them directly. Every call is written to the audit
log (audit.jsonl in cfpb-data/, next to the database), allowed or
blocked, mirroring core.py.

Differences from the banking core, all per CFPB-UPGRADE-PLAN.md:
  - Engine is DuckDB (columnar scans over 20M rows), not SQLite.
  - get_kpi reads the materialized kpi_cache table built at load
    time (plan section 4), instead of running a stored SQL string.
  - No masking: CFPB publishes no PII (plan section 2.4). The
    banking guardrails.mask_rows path is untouched and unused here.
"""
import datetime
import decimal
import json
from pathlib import Path

import duckdb

from guardrails_cfpb import ALLOWED_TABLES, BlockedQuery, validate_sql

ROOT = Path(__file__).resolve().parent.parent          # sentinel-mcp/
DATA = ROOT.parent / "cfpb-data"                       # ai-data-agent-project/cfpb-data/
DB = DATA / "cfpb.duckdb"
AUDIT = DATA / "audit.jsonl"

MAX_LIMIT = 500
DEFAULT_LIMIT = 100

SCHEMA_DOC = {
    "complaints": {
        "definition": "One row per consumer complaint submitted to the CFPB and sent to the company. Complaints are consumer allegations; CFPB does not verify the facts alleged. date_received runs 2011-12-01 to 2026-12-25 in this pinned snapshot; the most recent ~15 days are structurally incomplete because a complaint publishes only after the company responds/confirms the relationship or 15 days pass. product is the RAW product label as published - its names changed across eras (see product_map); use product_map for consistent product counts over time. timely is Yes/No: whether the company's response was timely. company_response is the outcome category (Closed with explanation, Closed with monetary relief, Closed with non-monetary relief, Closed with relief, Closed without relief, Closed, Untimely response, In progress). company is the company name exactly as published (affiliate/spelling variants are NOT merged). tags is Servicemember or Older American when present (NULL on ~95.7% of rows). zip_code is as published by CFPB (truncated/suppressed by CFPB for low-population areas).",
        "columns": ["complaint_id", "date_received", "product", "sub_product", "issue", "sub_issue", "company_public_response", "company", "state", "zip_code", "tags", "submitted_via", "date_sent_to_company", "company_response", "timely"],
    },
    "product_map": {
        "definition": "Dimension mapping each raw product label (product_raw) to a normalized label (product_normalized) so product counts are consistent across CFPB's taxonomy eras. 21 raw labels map to 14 normalized labels. Example: the three historical credit-reporting labels all map to 'Credit reporting or other personal consumer reports' (16,648,129 complaints combined). Join: complaints.product = product_map.product_raw.",
        "columns": ["product_raw", "product_normalized"],
    },
    "companies": {
        "definition": "One row per company name exactly as published (8,293 names; variants not merged). first_received and last_received are the earliest and latest date_received for that company; total_complaints is its complaint count in this snapshot.",
        "columns": ["company", "first_received", "last_received", "total_complaints"],
    },
    "kpi_cache": {
        "definition": "Precomputed KPI values materialized at load time, one row per KPI: kpi_name and kpi_value (a JSON scalar, or a JSON array of [label, count] pairs for breakdowns). get_kpi reads from here; prefer get_kpi over recomputing these.",
        "columns": ["kpi_name", "kpi_value"],
    },
}

KPI_DESCRIPTIONS = {
    "total_complaints": "Total complaints in the snapshot",
    "complaints_by_product": "Complaints grouped by NORMALIZED product (taxonomy eras merged via product_map)",
    "complaints_by_year": "Complaints grouped by calendar year of date_received (2026 is partial, through Dec 25)",
    "complaints_by_state": "Top 10 states by complaint count (state as published; excludes NULL state)",
    "complaints_by_issue": "Top 10 issues by complaint count (issue text as published)",
    "complaints_by_submitted_via": "Complaints grouped by submission channel (Web, Referral, Phone, Postal mail, Fax, Email)",
    "top_companies": "Top 10 companies by complaint count (names exactly as published)",
    "company_response_breakdown": "Complaints grouped by company response outcome category",
    "timely_response_rate": "Percentage of complaints where the company response was timely (timely = 'Yes'), rounded to 2 decimals",
    "monetary_relief_count": "Complaints closed with monetary relief",
    "servicemember_tagged_count": "Complaints tagged 'Servicemember'",
    "complaints_last_full_year": "Complaints received in calendar 2025, the last full year before the vintage year (recent weeks are structurally incomplete)",
}

METRICS = {
    "timely_response_rate": "timely_response_rate is the percentage of complaints whose timely field is 'Yes'. timely records whether the company responded to the consumer within the timeframe CFPB expects (a response within 15 calendar days). In this snapshot 19,980,198 of 20,097,836 complaints are timely, a rate of 99.41%. It measures response speed, not whether the consumer was satisfied or received relief.",
    "timely": "timely is the Yes/No field on each complaint recording whether the company's response was timely (sent within the 15-calendar-day window CFPB expects). 'Untimely response' also appears as a company_response category for complaints closed after an untimely response.",
    "company_response": "company_response is the outcome category CFPB records for each complaint: 'Closed with explanation' (company gave the consumer an explanation; 12,509,895 complaints), 'Closed with non-monetary relief' (company took an action other than payment, e.g. correcting a record; 6,675,818), 'Closed with monetary relief' (consumer received money, e.g. a refund or payment; 230,561), 'Closed with relief' (5,304), 'Closed without relief' (17,867), 'Closed' (17,611), 'Untimely response' (37,851), and 'In progress' (602,908 - the company has not yet closed the complaint).",
    "monetary_relief": "Monetary relief means the complaint's company_response is 'Closed with monetary relief' - the consumer received a monetary outcome such as a refund or payment, as opposed to non-monetary relief (an action like correcting a credit report) or an explanation only. monetary_relief_count counts these complaints: 230,561 in this snapshot, about 1.1% of all complaints.",
    "product_normalized": "product_normalized is the consistent product label from product_map. CFPB renamed product categories over time, so the raw product field splits single categories across eras: credit reporting appears as 'Credit reporting' (2012-2017), 'Credit reporting, credit repair services, or other personal consumer reports' (2017-2023) and 'Credit reporting or other personal consumer reports' (2023-present). Grouping by the raw field understates and fragments these categories; grouping by product_normalized (via a join to product_map) gives the true totals - 16,648,129 for credit reporting across all eras.",
    "complaint": "A complaint is one row in the complaints table: one consumer's submission to the CFPB about a financial product or service, sent by CFPB to the named company. Complaints are allegations as submitted by consumers; CFPB does not verify the facts alleged. Each complaint has a unique complaint_id.",
    "publication_lag": "Complaints enter the published database only after the company responds or confirms a commercial relationship with the consumer, or after 15 days, whichever comes first. The most recent ~15 days are therefore structurally incomplete, and short recent windows understate volume. This snapshot is a pinned vintage downloaded Dec 25, 2026; its latest date_received is 2026-12-25 and calendar 2026 is a partial year (7,415,542 complaints).",
    "complaints_last_full_year": "complaints_last_full_year is the count of complaints received in calendar 2025 (5,442,901). It is defined as the last complete calendar year before the vintage year because the current year is partial and its most recent weeks are incomplete due to publication lag - use it, not the partial current year, for year-over-year comparisons.",
    "tags": "tags marks complaints where the consumer self-identified with a group CFPB tracks: 'Servicemember' (604,484 complaints) or 'Older American'. Most complaints carry no tag - tags is NULL on about 95.7% of rows - so tag counts are floors for those populations, not totals.",
    "company": "company is the company name exactly as published by CFPB. The same firm can appear under affiliate or spelling variants, and v1 of this build does not merge them, so per-company counts are 'as published' counts. The companies table carries one row per published name with its first/last received dates and total.",
}

def _audit(tool, query, rows, status, reason=""):
    entry = {
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "tool": tool,
        "query": query,
        "rows_returned": rows,
        "status": status,
        "reason": reason,
    }
    with open(AUDIT, "a") as f:
        f.write(json.dumps(entry) + "\n")

def _connect():
    # Read-only at the engine level too: read_only=True refuses writes
    # and file changes even if a guardrail above it ever missed one.
    return duckdb.connect(str(DB), read_only=True)

def _jsonable(value):
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return float(value)
    return value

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
    except Exception as e:  # duckdb.Error and friends - surface, don't crash the server
        _audit("run_sql_readonly", sql, 0, "error", str(e))
        return {"error": f"SQL error: {e}", "rows": [], "row_count": 0}
    finally:
        conn.close()
    truncated = len(fetched) > limit
    rows = [
        {col: _jsonable(val) for col, val in zip(columns, row)}
        for row in fetched[:limit]
    ]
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
    if name not in KPI_DESCRIPTIONS:
        _audit("get_kpi", kpi_name, 0, "blocked", "unknown KPI")
        return {"error": f"Unknown KPI '{kpi_name}'.", "available_kpis": KPI_DESCRIPTIONS}
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT kpi_value FROM kpi_cache WHERE kpi_name = ?", [name]
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        _audit("get_kpi", name, 0, "error", "KPI missing from kpi_cache")
        return {"error": f"KPI '{name}' is not in the cache.", "available_kpis": KPI_DESCRIPTIONS}
    value = json.loads(row[0])
    _audit("get_kpi", name, 1, "allowed")
    return {"kpi": name, "definition": KPI_DESCRIPTIONS[name], "value": value}

def explain_metric(metric_name: str = "") -> dict:
    name = metric_name.strip().lower()
    if name not in METRICS:
        _audit("explain_metric", metric_name, 0, "blocked", "unknown metric")
        return {"error": f"Unknown metric '{metric_name}'.", "available_metrics": sorted(METRICS)}
    _audit("explain_metric", name, 1, "allowed")
    return {"metric": name, "definition": METRICS[name]}
