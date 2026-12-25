"""SentinelMCP server - run with:  .venv/bin/python server/server.py

Exposes four read-only tools over the synthetic banking database:
describe_schema, run_sql_readonly, get_kpi, explain_metric.
All logic and guardrails live in core.py / guardrails.py; this file is
only the MCP transport wrapper (stdio).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp.server.fastmcp import FastMCP

import core

mcp = FastMCP("SentinelMCP")

@mcp.tool()
def describe_schema(table: str = "") -> dict:
    """List allowlisted tables and columns, with plain-English definitions.
    Pass a table name for just that table. Sensitive columns are marked."""
    return core.describe_schema(table)

@mcp.tool()
def run_sql_readonly(sql: str, limit: int = 100) -> dict:
    """Run one SELECT query against the banking database. Writes, DDL,
    stacked queries and non-allowlisted tables are blocked. Sensitive
    columns (names, account numbers) are masked. Max 500 rows."""
    return core.run_sql_readonly(sql, limit)

@mcp.tool()
def get_kpi(kpi_name: str = "") -> dict:
    """Run a pre-validated KPI query by name (alerts_by_rule,
    alerts_by_disposition, customers_by_segment, customers_by_risk,
    transactions_by_channel, cases_by_status, accounts_by_type,
    accounts_by_status, total_customers, total_transactions).
    Call with no name to list what exists."""
    return core.get_kpi(kpi_name)

@mcp.tool()
def explain_metric(metric_name: str = "") -> dict:
    """Return the written definition behind a metric or term (alert,
    structuring, amount_flagged, risk_rating, disposition, case), so
    answers cite definitions instead of inventing them."""
    return core.explain_metric(metric_name)

if __name__ == "__main__":
    mcp.run()
