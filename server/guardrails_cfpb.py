"""Guardrails for the CFPB build of SentinelMCP (Session 3 migration).

Same design as guardrails.py - every SQL string passes validate_sql()
before it touches the database:
  1. One statement only - no stacked queries ("; SELECT ...").
  2. SELECT (or WITH ... SELECT) only - writes and DDL are rejected.
  3. Every table named in FROM / JOIN must be on the CFPB allowlist.
  4. DuckDB file-access surface is blocked explicitly: the engine can
     read files and URLs natively (read_csv, read_parquet, ATTACH,
     COPY, INSTALL/LOAD extensions, httpfs), so those verbs and
     functions are forbidden on top of the banking set. The database
     itself is also opened read-only in core_cfpb._connect(), so this
     text layer is the first of two.

No masking here: CFPB publishes no PII (names, account numbers and
SSNs are never released; ZIP is truncated/suppressed by CFPB before
publication), so the banking build's mask step is retired for this
dataset - see CFPB-UPGRADE-PLAN.md section 2.4. guardrails.py and its
masking stay in place, untouched, for the banking server.
"""
import re

ALLOWED_TABLES = {"complaints", "companies", "product_map", "kpi_cache"}

FORBIDDEN = {
    # banking set
    "insert", "update", "delete", "drop", "alter", "create", "replace",
    "truncate", "attach", "detach", "pragma", "vacuum", "grant", "revoke",
    # DuckDB file / extension / network surface (plan section 2.3)
    "copy", "install", "load", "export", "import",
}

# File-access and catalog functions, blocked wherever they appear -
# a bare "SELECT read_csv('/etc/passwd')" names no table, and a scalar
# file read smuggled into an allowlisted query must fail too.
FORBIDDEN_FUNCTIONS = {
    "read_csv", "read_csv_auto", "read_parquet", "parquet_scan",
    "read_json", "read_json_auto", "read_ndjson", "read_text",
    "read_blob", "read_file", "csv_scan", "json_scan", "st_read",
    "st_read_osm", "parquet_file_metadata", "parquet_kv_metadata",
    "parquet_schema", "glob", "duckdb_tables", "duckdb_columns",
    "duckdb_schemas", "duckdb_databases", "duckdb_functions",
    "duckdb_settings", "current_setting", "setseed",
}

class BlockedQuery(Exception):
    """Raised when a query fails a guardrail. The message is safe to show."""

def validate_sql(sql: str) -> str:
    """Return the cleaned SQL, or raise BlockedQuery with the reason."""
    if not sql or not sql.strip():
        raise BlockedQuery("Empty query.")
    cleaned = sql.strip().rstrip(";").strip()

    if ";" in cleaned:
        raise BlockedQuery("Blocked: multiple statements are not allowed.")

    words = re.findall(r"[A-Za-z_]+", cleaned)
    if not words:
        raise BlockedQuery("Blocked: could not parse query.")
    first = words[0].lower()
    if first not in ("select", "with"):
        raise BlockedQuery(f"Blocked: only SELECT queries are allowed, got '{words[0].upper()}'.")

    lowered = {w.lower() for w in words}
    hits = lowered & FORBIDDEN
    if hits:
        raise BlockedQuery(f"Blocked: forbidden keyword(s): {', '.join(sorted(hits))}.")
    fhits = lowered & FORBIDDEN_FUNCTIONS
    if fhits:
        raise BlockedQuery(f"Blocked: forbidden function(s): {', '.join(sorted(fhits))}.")

    # Table allowlist: every FROM / JOIN target must be allowed.
    # Subqueries are covered because each FROM/JOIN in the text is checked.
    # EXTRACT(field FROM source) and friends use FROM as syntax, not as a
    # table reference - blank those clauses out first, or a legitimate
    # EXTRACT(year FROM date_received) reads as a non-allowlisted table.
    for_tables = re.sub(
        r"\b(?:extract|substring|position|trim)\s*\([^()]*?\bfrom\b[^()]*?\)",
        "f(0)", cleaned, flags=re.IGNORECASE)
    tables = re.findall(r"\b(?:from|join)\s+([A-Za-z_][A-Za-z0-9_]*)", for_tables, re.IGNORECASE)
    if not tables:
        raise BlockedQuery("Blocked: query names no table.")
    bad = [t for t in tables if t.lower() not in ALLOWED_TABLES]
    if bad:
        raise BlockedQuery(f"Blocked: table(s) not on allowlist: {', '.join(bad)}.")
    return cleaned
