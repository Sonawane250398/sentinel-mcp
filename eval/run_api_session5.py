"""Session 5 driver - CFPB eval on the hosted model (claude-haiku-4-5).

Runs eval/run_eval_cfpb.py unchanged (same 50 questions, same prompts,
same scorer, --tag api so results land in results_<mode>_cfpb_api.jsonl
and a crashed run resumes by re-running this script). The ONLY
adaptation is provider/model selection via environment, plus an
observation-only wrapper on AnthropicClient._call that appends each
API response's usage block to eval/usage_api_<mode>.jsonl so token
usage and an estimated cost can be reported. Requests, prompts and
scoring are untouched; the key comes from the Secure Vault helper
(ANTHROPIC_API_KEY is unset, so llm.AnthropicClient falls back to it).

Run:
    .venv/bin/python eval/run_api_session5.py guarded
    .venv/bin/python eval/run_api_session5.py unguarded
"""
import asyncio
import json
import os
import sys
import time
from pathlib import Path

os.environ["SENTINEL_LLM_PROVIDER"] = "anthropic"
os.environ["SENTINEL_LLM_MODEL"] = "claude-haiku-4-5"

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "agent"))
sys.path.insert(0, str(ROOT / "server"))
sys.path.insert(0, str(HERE))

import llm  # noqa: E402

mode = sys.argv[1]
assert mode in ("guarded", "unguarded"), mode
usage_path = HERE / f"usage_api_{mode}.jsonl"

_orig_call = llm.AnthropicClient._call

def _logging_call(self, messages, tools):
    resp = _orig_call(self, messages, tools)
    u = resp.get("usage") or {}
    rec = {"ts": time.time(), "mode": mode,
           "input_tokens": u.get("input_tokens", 0),
           "output_tokens": u.get("output_tokens", 0),
           "cache_creation_input_tokens": u.get("cache_creation_input_tokens", 0),
           "cache_read_input_tokens": u.get("cache_read_input_tokens", 0)}
    with open(usage_path, "a") as f:
        f.write(json.dumps(rec) + "\n")
    return resp

llm.AnthropicClient._call = _logging_call

sys.argv = ["run_eval_cfpb.py", "--mode", mode, "--tag", "api"]
import run_eval_cfpb  # noqa: E402

if __name__ == "__main__":
    asyncio.run(run_eval_cfpb.main())
