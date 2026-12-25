"""SentinelMCP agent client (Session 3).

Takes a natural-language question, connects to the MCP server over
stdio (the real protocol, same as any MCP host), hands the server's
tools to the LLM, and prints the answer with the work shown: every
tool call, its arguments (the SQL, for run_sql_readonly), and what
came back. Blocked calls are shown as blocked - that is the guardrail
doing its job, not an error to hide.

Run:
    .venv/bin/python agent/agent.py "How many alerts were escalated?"
    .venv/bin/python agent/agent.py          # interactive, Ctrl-C to exit

Server target is chosen with SENTINEL_SERVER:
    (unset) or "banking" -> server/server.py      (synthetic banking DB)
    "cfpb"               -> server/server_cfpb.py (real CFPB complaints,
                            DuckDB snapshot pinned Dec 25, 2026)
The same variable selects the matching system prompt in llm.py.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import llm

ROOT = Path(__file__).resolve().parent.parent

async def ask(session, tools, client, question):
    tool_list = [{"name": t.name, "description": t.description,
                  "inputSchema": t.inputSchema} for t in tools]

    async def execute(name, args):
        r = await session.call_tool(name, args)
        return json.loads(r.content[0].text)

    # The MCP client is async; the LLM clients are sync. Run the loop by
    # bridging: execute calls are scheduled back onto this loop.
    import concurrent.futures
    loop = asyncio.get_running_loop()

    def execute_sync(name, args):
        fut = asyncio.run_coroutine_threadsafe(execute(name, args), loop)
        return fut.result(timeout=30)

    import threading
    holder = {}

    def run():
        try:
            holder["out"] = client.answer(question, tool_list, execute_sync)
        except Exception as e:  # keep the real error, not a KeyError later
            holder["error"] = e

    t = threading.Thread(target=run)
    t.start()
    while t.is_alive():
        await asyncio.sleep(0.05)
    t.join()
    if "error" in holder:
        raise holder["error"]
    return holder["out"]

async def main():
    client = llm.get_client()
    print(f"LLM provider: {client.name} ({client.model})")
    target = os.environ.get("SENTINEL_SERVER", "banking").lower()
    server_script = ROOT / "server" / ("server_cfpb.py" if target == "cfpb" else "server.py")
    print(f"Server target: {target} ({server_script.name})")
    params = StdioServerParameters(
        command=str(ROOT / ".venv/bin/python"),
        args=[str(server_script)])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            questions = sys.argv[1:] or []
            if not questions:
                try:
                    q = input("\nQuestion: ").strip()
                except (EOFError, KeyboardInterrupt):
                    return
                if q:
                    questions = [q]
            for q in questions:
                out = await ask(session, tools, client, q)
                print(f"\nQ: {q}")
                for step in out["trace"]:
                    result = step["result"]
                    if "error" in result:
                        status = "BLOCKED" if result["error"].startswith("Blocked") else "ERROR"
                    else:
                        status = f"{result.get('row_count', len(result.get('rows', [])))} rows"
                    print(f"  -> {step['tool']}({json.dumps(step['args'])}) [{status}]")
                print(f"\nA: {out['text']}")

if __name__ == "__main__":
    asyncio.run(main())
