"""SentinelMCP server, CFPB build - run with:  .venv/bin/python server/server_cfpb.py

Exposes the same four read-only tools as server.py, over the real
CFPB Consumer Complaint Database (DuckDB, vintage pinned Dec 25,
2026): describe_schema, run_sql_readonly, get_kpi, explain_metric.
All logic and guardrails live in core_cfpb.py / guardrails_cfpb.py;
this file is only the MCP transport wrapper (stdio). The banking
server (server.py) is unchanged and runs independently.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp.server.fastmcp import FastMCP

import core_cfpb as core

mcp = FastMCP("SentinelMCP-CFPB")

@mcp.tool()
def describe_schema(table: str = "") -> dict:
    """List allowlisted CFPB tables and columns, with plain-English
    definitions. Pass a table name for just that table."""
    return core.describe_schema(table)

@mcp.tool()
def run_sql_readonly(sql: str, limit: int = 100) -> dict:
    """Run one SELECT query against the CFPB complaints database
    (20,097,836 complaints). Writes, DDL, stacked queries, file-access
    functions (read_csv, read_parquet, ATTACH, COPY...) and
    non-allowlisted tables are blocked. Max 500 rows."""
    return core.run_sql_readonly(sql, limit)

@mcp.tool()
def get_kpi(kpi_name: str = "") -> dict:
    """Return a precomputed KPI by name (total_complaints,
    complaints_by_product, complaints_by_year, complaints_by_state,
    complaints_by_issue, complaints_by_submitted_via, top_companies,
    company_response_breakdown, timely_response_rate,
    monetary_relief_count, servicemember_tagged_count,
    complaints_last_full_year). Call with no name to list what exists."""
    return core.get_kpi(kpi_name)

@mcp.tool()
def explain_metric(metric_name: str = "") -> dict:
    """Return the written definition behind a CFPB metric or term
    (timely_response_rate, timely, company_response, monetary_relief,
    product_normalized, complaint, publication_lag,
    complaints_last_full_year, tags, company), so answers cite
    definitions instead of inventing them."""
    return core.explain_metric(metric_name)

if __name__ == "__main__":
    mcp.run()
