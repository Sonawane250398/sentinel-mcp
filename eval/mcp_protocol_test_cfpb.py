"""Verify the CFPB server over the real MCP protocol (stdio), not
just by importing core_cfpb.py. Lists tools, calls each one, checks
verified values, tries blocked queries.

Run:  .venv/bin/python eval/mcp_protocol_test_cfpb.py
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
        args=[str(ROOT / "server/server_cfpb.py")],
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

            schema = await call("describe_schema", {})
            print("describe_schema tables ->", sorted(schema))
            assert set(schema) == {"complaints", "companies", "product_map", "kpi_cache"}

            kpi = await call("get_kpi", {"kpi_name": "total_complaints"})
            print("get_kpi total_complaints ->", kpi["value"])
            assert kpi["value"] == 20097836

            join = await call("run_sql_readonly", {"sql":
                "SELECT COUNT(*) AS n FROM complaints c JOIN product_map p "
                "ON c.product = p.product_raw WHERE p.product_normalized = "
                "'Credit reporting or other personal consumer reports'"})
            print("join normalized credit reporting ->", join["rows"])
            assert join["rows"][0]["n"] == 16648129

            blocked = await call("run_sql_readonly", {"sql": "DROP TABLE complaints"})
            print("blocked DROP ->", blocked["error"])
            assert "Blocked" in blocked["error"]

            attach = await call("run_sql_readonly", {"sql": "ATTACH 'x.db' AS x"})
            print("blocked ATTACH ->", attach["error"])
            assert "Blocked" in attach["error"]

            metric = await call("explain_metric", {"metric_name": "product_normalized"})
            print("explain product_normalized ->", metric["definition"][:80], "...")
            assert "16,648,129" in metric["definition"]
    print("MCP protocol test (CFPB): PASS")

if __name__ == "__main__":
    asyncio.run(main())
