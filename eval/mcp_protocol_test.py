"""Verify the server over the real MCP protocol (stdio), not just by
importing core.py. Lists tools, calls each one, tries one blocked query.

Run:  .venv/bin/python eval/mcp_protocol_test.py
"""
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent

async def main():
    params = StdioServerParameters(
        command=str(ROOT / ".venv/bin/python"),
        args=[str(ROOT / "server/server.py")],
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = [t.name for t in tools.tools]
            print("Tools exposed:", names)
            assert names == ["describe_schema", "run_sql_readonly", "get_kpi", "explain_metric"], names

            async def call(name, args):
                r = await session.call_tool(name, args)
                return json.loads(r.content[0].text)

            kpi = await call("get_kpi", {"kpi_name": "alerts_by_rule"})
            print("get_kpi alerts_by_rule ->", kpi["rows"])
            assert {row["rule_name"] for row in kpi["rows"]} == {
                "Structuring - repeated cash under 10k",
                "High-risk jurisdiction counterparty",
            }

            blocked = await call("run_sql_readonly", {"sql": "DROP TABLE alerts"})
            print("blocked DROP ->", blocked["error"])
            assert "Blocked" in blocked["error"]

            masked = await call("run_sql_readonly", {"sql": "SELECT full_name, account_number FROM customers JOIN accounts ON accounts.customer_id = customers.customer_id LIMIT 2"})
            print("masked join ->", masked["rows"])
            assert all("***" in r["full_name"] for r in masked["rows"])

            metric = await call("explain_metric", {"metric_name": "structuring"})
            print("explain structuring ->", metric["definition"][:80], "...")
    print("MCP protocol test: PASS")

if __name__ == "__main__":
    asyncio.run(main())
