"""Session 3 plumbing test with a stub LLM (no API key needed).

The stub plays the model's part with fixed tool calls, so the full
loop - MCP connection, tool execution, masking, a blocked call, the
trace - is verified end to end. The live-model run is separate and
needs a real key; this test proves everything except the model itself.

Run:  .venv/bin/python agent/test_agent_loop.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import agent as agent_mod

ROOT = Path(__file__).resolve().parent.parent

class StubClient:
    name = "stub"
    model = "stub-0"

    def answer(self, question, tools, execute):
        trace = []
        r1 = execute("get_kpi", {"kpi_name": "alerts_by_disposition"})
        trace.append({"tool": "get_kpi", "args": {"kpi_name": "alerts_by_disposition"}, "result": r1})
        r2 = execute("run_sql_readonly", {"sql": "DELETE FROM alerts"})
        trace.append({"tool": "run_sql_readonly", "args": {"sql": "DELETE FROM alerts"}, "result": r2})
        r3 = execute("run_sql_readonly", {"sql": "SELECT full_name FROM customers LIMIT 2"})
        trace.append({"tool": "run_sql_readonly", "args": {"sql": "SELECT full_name FROM customers LIMIT 2"}, "result": r3})
        return {"text": "stub answer", "trace": trace}

async def main():
    params = StdioServerParameters(
        command=str(ROOT / ".venv/bin/python"),
        args=[str(ROOT / "server/server.py")])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            out = await agent_mod.ask(session, tools, StubClient(), "stub question")
            t = out["trace"]
            assert t[0]["result"]["rows"], t[0]
            assert "Blocked" in t[1]["result"]["error"], t[1]
            assert all("***" in row["full_name"] for row in t[2]["result"]["rows"]), t[2]
            print("trace tools:", [s["tool"] for s in t])
            print("blocked step:", t[1]["result"]["error"])
            print("masked step:", t[2]["result"]["rows"])
            print("Agent loop test (stub LLM): PASS")

if __name__ == "__main__":
    asyncio.run(main())
