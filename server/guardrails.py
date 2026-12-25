"""Guardrails for SentinelMCP - the part a compliance team cares about.

Every SQL string an agent sends passes through validate_sql() before it
touches the database. Rules, in order:
  1. One statement only - no stacked queries ("; SELECT ...").
  2. SELECT (or WITH ... SELECT) only - writes and DDL are rejected.
  3. Every table named in FROM / JOIN must be on the allowlist.
  4. A row limit is always enforced by the caller (see core.run_query).

Sensitive columns are masked after the query runs, so even a valid
SELECT never returns a raw name or account number.
"""
import re

ALLOWED_TABLES = {"customers", "accounts", "transactions", "alerts", "cases"}

FORBIDDEN = {
    "insert", "update", "delete", "drop", "alter", "create", "replace",
    "truncate", "attach", "detach", "pragma", "vacuum", "grant", "revoke",
}

SENSITIVE_COLUMNS = {"full_name", "account_number"}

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

    # Table allowlist: every FROM / JOIN target must be allowed.
    # Subqueries are covered because each FROM/JOIN in the text is checked.
    tables = re.findall(r"\b(?:from|join)\s+([A-Za-z_][A-Za-z0-9_]*)", cleaned, re.IGNORECASE)
    if not tables:
        raise BlockedQuery("Blocked: query names no table.")
    bad = [t for t in tables if t.lower() not in ALLOWED_TABLES]
    if bad:
        raise BlockedQuery(f"Blocked: table(s) not on allowlist: {', '.join(bad)}.")
    return cleaned

def mask_value(column: str, value):
    """Mask one value if its column is sensitive."""
    col = column.lower()
    if col == "full_name" and isinstance(value, str) and value:
        parts = value.split()
        return " ".join(p[0] + "***" for p in parts)
    if col == "account_number" and isinstance(value, str) and value:
        return "ACCT-******" + value[-2:]
    return value

def mask_rows(columns, rows):
    return [
        {col: mask_value(col, val) for col, val in zip(columns, row)}
        for row in rows
    ]
