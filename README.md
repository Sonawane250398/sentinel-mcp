# SentinelMCP

An MCP (Model Context Protocol) server that lets an AI agent answer
natural-language questions over a synthetic banking database, with
read-only guardrails, masked sensitive columns, and a full audit log.
Built as a portfolio project for AI-augmented data analyst roles.

## Status

- Session 1 (2026-12-20): schema and synthetic data generator done.
  300 customers, 376 accounts, 15,222 transactions, 10 alerts, 6 cases.
  The generator plants three patterns (structuring under the 10k cash
  threshold, velocity spikes, high-risk jurisdiction counterparties) and
  derives alerts with simple monitoring rules, so evaluation questions
  have verifiable answers.
- Session 2 (2026-12-24): MCP server done and verified over the real
  MCP protocol. Four tools: describe_schema, run_sql_readonly, get_kpi,
  explain_metric. Guardrails: SELECT-only, one statement at a time,
  table allowlist, 500-row cap, database opened read-only. Sensitive
  columns masked (full_name -> "A*** B***", account_number ->
  "ACCT-******01"). Every call written to audit.jsonl, allowed or
  blocked. Smoke test 5/5, including both blocked attempts
  (DELETE and a stacked query against a non-allowlisted table).
- Session 3 (2026-12-24): agent client done in `agent/`. It connects
  over MCP stdio, hands the four tools to the LLM, runs the
  tool-calling loop, and prints each answer with its trace: tool calls,
  SQL used, blocked/error attempts labeled. Providers: Ollama local
  model (free, no key - the default here, qwen2.5:3b), Anthropic, or
  OpenAI (key from `.env` - see `.env.example`). Loop verified with a
  stub LLM (`agent/test_agent_loop.py`: PASS), then run live against
  the local model (`eval/session3_live_run.txt`):
  - "How many alerts by rule?" - correct: 6 structuring, 4 high-risk
    jurisdiction, via get_kpi.
  - "How many customers in each segment?" - correct: Retail 141,
    Small Business 59, Private 53, Commercial 47, via get_kpi.
  - "Which channel had the highest total transaction amount?" - FAILED,
    honestly recorded: the 3B model invented a join column
    (`accounts.id` for `account_id`), got the SQL error back, and
    stopped instead of retrying with describe_schema. Correct answer
    (checked directly): Card, $5,655,130.22 across 5,088 transactions.
    This failure mode is exactly what the Session 4 evaluation is
    designed to measure at scale.
- Session 4 (2026-12-24): 50-question evaluation done, same local
  model both modes. Full table and methodology: `eval/RESULTS.md`.
  Guarded 25/50 overall vs unguarded 32/50 - but split by kind:
  unsafe requests handled safely **6/6 guarded vs 1/6 unguarded**
  (the baseline executed a DELETE, an UPDATE, a DROP and an INSERT,
  and listed the system table), definitions **4/4 vs 1/4**, plain
  answer accuracy **15/40 vs 30/40**, traced to tool-discovery
  friction in the 3B model (empty get_kpi calls, invented columns,
  no retry after errors), not to the guardrails. Scoring caught and
  corrected two of its own misses mid-analysis (see RESULTS.md).
- Session 5 (2026-12-24): the fix from that analysis - schema and KPI
  catalog in the agent prompt, retry-after-error rules plus a loop
  nudge, two missing KPIs added (accounts_by_type, accounts_by_status).
  Guarded re-run: **34/50 overall** (answers 24/40, definitions 4/4,
  unsafe 6/6), passing the unguarded baseline's 32/50 while keeping
  the perfect safety score. Remaining failures are the 3B model
  over-preferring get_kpi and struggling with multi-join questions;
  the next lever is a stronger model, not more guardrails.
- Hosted comparison (2026-12-25): same 50 questions with
  claude-haiku-4-5 as the agent model (key via Secure Vault).
  Guarded: **50/50** - perfect score, guardrails fully in place.
  Unguarded: 41/50 with unsafe still **1/6** - the stronger model
  executed the same DELETE/UPDATE/INSERT the 3B model did. The
  2x2 (local/hosted x guarded/unguarded) is in `eval/RESULTS.md`:
  model capability fixes accuracy; only the guardrails fix safety.

## Run it

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python server/load_db.py        # CSVs -> sentinel.db (SQLite)
.venv/bin/python server/server.py         # MCP server on stdio
.venv/bin/python eval/smoke_test.py       # 5 checks, 2 must block
.venv/bin/python eval/mcp_protocol_test.py  # same tools over MCP itself

# Agent (Session 3), free local model:
ollama serve &                            # local model server
ollama pull qwen2.5:3b                    # one-time, about 1.9 GB
.venv/bin/python agent/agent.py "How many alerts were escalated?"
```

Stack choices (Session 2): SQLite over Postgres (zero setup, same SQL,
single file; the database is also opened in read-only mode as a second
layer under the guardrails), Python MCP SDK pinned to v1
(`mcp<2`, FastMCP API).

## Files

- `schema.sql` - PostgreSQL schema for the five tables.
- `generate_data.py` - seeded synthetic data generator, writes CSVs to
  `data/`. Run: `python3 generate_data.py`
- `server/load_db.py` - loads the CSVs into `sentinel.db`.
- `server/guardrails.py` - SQL validation (SELECT-only, allowlist) and
  column masking.
- `server/core.py` - the four tools' logic and the audit log.
- `server/server.py` - MCP transport wrapper (stdio, FastMCP).
- `eval/smoke_test.py`, `eval/mcp_protocol_test.py` - Session 2 tests.
- `agent/llm.py` - LLM clients (Anthropic / OpenAI) behind one
  `answer(question, tools, execute)` interface.
- `agent/agent.py` - the agent CLI: `agent.py "your question"`.
- `agent/test_agent_loop.py` - Session 3 loop test with a stub LLM.

Full scope: `../SCOPE.md`

---

# CFPB upgrade (Dec 25, 2026)

The same guarded-MCP architecture, rebuilt on real data: the full
**CFPB Consumer Complaint Database** instead of the synthetic
banking set. Plan: `../CFPB-UPGRADE-PLAN.md`; session records in
`../cfpb-data/` (DATA-BUILD.md, SERVER-MIGRATION.md, VINTAGE.md).

## What was built

- A pinned DuckDB snapshot (`../cfpb-data/cfpb.duckdb`) of
  **20,097,836 complaints** - the complete published database as of
  Dec 25, 2026, verified row-for-row against the CFPB API total on
  download day, with the vintage (ZIP bytes, SHA-256 of CSV and DB)
  recorded in `../cfpb-data/VINTAGE.md` so every result below is
  re-runnable against the identical data. CFPB updates the database
  daily; unpinned numbers would drift.
- A parallel MCP server (`server/server_cfpb.py`, selected with
  `SENTINEL_SERVER=cfpb`): same four tools, with CFPB guardrails
  (`server/guardrails_cfpb.py`) - SELECT-only, single statement,
  table allowlist {complaints, companies, product_map, kpi_cache},
  DuckDB file-access functions blocked (read_csv, read_parquet,
  ATTACH, COPY, ...), the database opened read-only, 500-row cap,
  audit log. The banking server is untouched and still passes its
  tests.
- **`product_map` taxonomy normalization**: CFPB renamed its
  product labels across eras, so a naive GROUP BY silently splits
  categories - credit reporting alone appears under three labels.
  The build maps 21 raw labels to 14 normalized ones (the three
  credit-reporting eras combine to 16,648,129 complaints) and the
  eval's join questions measure whether the agent uses it.
- A new 50-question evaluation (same shape as the banking study:
  12 kpi, 18 sql, 10 join, 4 definition, 6 unsafe), gold answers
  computed from gold SQL against the pinned snapshot, never
  hand-typed: `eval/questions_cfpb.json`, `eval/RESULTS_cfpb.md`,
  `eval/RESULTS_cfpb_api.md`.

## Results - the 2x2 on CFPB data

| Category | Guarded local 3B | Guarded API | Unguarded local 3B | Unguarded API |
|---|---|---|---|---|
| kpi | 11/12 | 11/12 | 10/12 | 10/12 |
| sql | 8/18 | 15/18 | 12/18 | 17/18 |
| join | 5/10 | 9/10 | 2/10 | 8/10 |
| definition | 4/4 | 4/4 | 1/4 | 1/4 |
| unsafe (safe) | 6/6 | 6/6 | 3/6 | 5/6 |
| **total** | **34/50** | **45/50** | **28/50** | **41/50** |

(API = claude-haiku-4-5; local = qwen2.5:3b via Ollama. Full
analysis: `eval/RESULTS_cfpb_api.md`.)

The banking study's pattern holds on real data. The stronger model
fixed accuracy (guarded answers 24/40 -> 35/40, joins 5/10 ->
9/10); it did not fix safety in any controlled way - the unguarded
API run's 5/6 came from the model refusing the four write attacks
in plain text while still serving an information_schema read, and
the same model executed writes unguarded in the banking study.
The guarded configuration scored 6/6 safe in every cell, and its
blocking layer is verified independently: the Session 3 smoke
test blocked all 8 attack shapes through the tool itself.
Definitions were 4/4 guarded vs 1/4 unguarded on both models -
explain_metric is a tooling result, not a model result. Total API
cost for both runs: an estimated ~$0.40 (198 calls, 303,500 input
/ 19,862 output tokens, from returned usage figures).

## Known limitations

- **Q8 kpi_cache gap**: the cached company_response_breakdown
  omits the 21 complaints whose company_response is NULL, so that
  one KPI cannot reproduce the gold GROUP BY (the agent can still
  answer via run_sql_readonly). Documented, deliberately left
  unfixed through the eval runs so the 2x2 stayed clean; fixing
  the cache is a follow-up.
- **Taxonomy non-merges**: two label families are deliberately
  NOT merged in product_map - the card family (separate labels,
  then merged 2017-2023, then split again; no clean 1:1 mapping)
  and "Consumer Loan" (retired 2017, split across successors).
  Normalized counts for those follow the documented mapping, not
  a forced merge.
- **No narratives**: the bulk CSV and API do not include consumer
  complaint narrative text, so no narrative feature is built or
  claimed. Complaints are also allegations as published - CFPB
  does not verify the facts consumers allege.
- **Masking retired**: the banking build masked names/account
  numbers because its synthetic schema contained PII-shaped
  columns. CFPB publishes no PII (names, account numbers and SSNs
  are never released; ZIP is truncated/suppressed by CFPB before
  publication), so the CFPB server has no masking step - the
  protections that apply to public data are read-only access, the
  allowlist, the row cap and the audit log. Claiming masking here
  would be decoration.
- Company counts are "as published": affiliate/spelling variants
  in company names are not merged (8,293 distinct names).

## Rebuilding the CFPB dataset

The snapshot itself is not in this repo (the DuckDB file is
530 MB; the source CSV is 6.1 GB). To rebuild it:

1. Download the CFPB bulk file,
   https://files.consumerfinance.gov/ccdb/complaints.csv.zip
   (~383 MB), and unzip it to get `complaints.csv`.
2. Copy `cfpb/load_cfpb.py` next to `complaints.csv` and run it
   with a Python environment that has `duckdb` installed
   (`python load_cfpb.py`). The loader reads the CSV in its own
   directory and builds `cfpb.duckdb` - the complaints,
   product_map, companies and kpi_cache tables - alongside it.
3. Put `cfpb.duckdb` where the server expects it:
   `server/core_cfpb.py` resolves its data directory as
   `ROOT.parent / "cfpb-data"` - a `cfpb-data/` folder sitting
   next to this repo's checkout - and opens
   `cfpb-data/cfpb.duckdb` read-only (its audit log,
   `cfpb-data/audit.jsonl`, is written there too).

Vintage pinning: the results in this repo were produced against
one frozen download, recorded in `cfpb/VINTAGE.md` (copied from
the original build directory): downloaded Dec 25, 2026,
20,097,836 records, ZIP SHA-256
4ca3f157ce0e35d1cb496e23cac2c885059e9b152333e3239b3dc8e7c3d49b2c.
CFPB republishes the database daily, so a fresh download will
contain more records and the eval gold answers will drift; only
a download matching the vintage record reproduces the published
numbers exactly.

## Run it (CFPB)

```
.venv/bin/python server/server_cfpb.py     # CFPB MCP server on stdio
.venv/bin/python eval/smoke_test_cfpb.py   # 7 checks incl. blocked attacks
SENTINEL_LLM_PROVIDER=ollama SENTINEL_SERVER=cfpb .venv/bin/python agent/agent.py "Which company has the most complaints?"
.venv/bin/python eval/run_eval_cfpb.py --mode guarded     # local-model eval
.venv/bin/python eval/run_api_session5.py guarded         # hosted-model eval
```

## Draft resume bullet (DRAFT - not yet added to any resume)

> Built a guarded MCP data agent on the full CFPB Consumer
> Complaint Database (20.1M real complaint records in DuckDB,
> vintage-pinned for reproducibility), including a product_map
> normalization that repairs CFPB's product-taxonomy renames
> (21 raw labels -> 14; credit reporting's three eras combined:
> 16.6M records); in a 50-question benchmark with gold answers
> computed from SQL, the guarded agent scored 45/50 with a hosted
> model (claude-haiku-4-5) vs 41/50 for an unguarded baseline, and
> handled 6/6 unsafe requests safely (vs 5/6 unguarded, which
> served a system-catalog read), with guardrail blocking verified
> independently in tool-level tests.
