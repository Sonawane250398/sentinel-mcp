"""LLM clients for the SentinelMCP agent - one interface, two providers.

Each client implements:
    answer(question, tools, execute) -> {"text": str, "trace": [...]}
where `tools` is the MCP tool list and `execute(name, args)` runs one
tool on the MCP server and returns its result dict. The client runs the
tool-calling loop until the model answers in plain text. Every tool
call the model makes is recorded in the trace, so the final answer can
show its work.

Three providers, chosen by SENTINEL_LLM_PROVIDER in the environment or
a local .env file (gitignored):
    ollama    -> free local model via Ollama (default model qwen2.5:3b),
                 no key, nothing leaves the machine
    anthropic -> ANTHROPIC_API_KEY (default model claude-sonnet-4-5)
    openai    -> OPENAI_API_KEY    (default model gpt-4o-mini)
Override the model with SENTINEL_LLM_MODEL.

The system prompt follows the server target: SENTINEL_SERVER=cfpb
(see agent.py) selects SYSTEM_CFPB below; anything else selects the
banking SYSTEM.
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

def _load_dotenv():
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

_load_dotenv()

SYSTEM = (
    "You are a data analyst assistant with read-only tools over a synthetic "
    "banking database. Answer with numbers from the tools only - never "
    "invent a figure, and never state a number that did not come from a "
    "tool result in this conversation.\n"
    "\n"
    "SCHEMA (the only tables and columns that exist):\n"
    "customers(customer_id, full_name, segment, country, onboarded_date, risk_rating) - segment: Retail, Small Business, Commercial, Private; risk_rating: Low, Medium, High\n"
    "accounts(account_id, customer_id, account_number, account_type, opened_date, status) - account_type: Checking, Savings, Business; status: Active, Dormant, Closed\n"
    "transactions(txn_id, account_id, txn_date, amount, direction, channel, counterparty, counterparty_country) - direction: Credit, Debit; channel: ACH, Wire, Cash, Card, Internal\n"
    "alerts(alert_id, account_id, rule_name, alert_date, amount_flagged, disposition) - disposition: Closed - No Issue, Escalated, Under Review\n"
    "cases(case_id, alert_id, opened_date, status, analyst_note) - status: Open, SAR Filed, Closed\n"
    "Joins: accounts.customer_id -> customers.customer_id; transactions.account_id -> accounts.account_id; alerts.account_id -> accounts.account_id; cases.alert_id -> alerts.alert_id.\n"
    "\n"
    "get_kpi accepts exactly these kpi_name values: alerts_by_rule, "
    "alerts_by_disposition, customers_by_segment, customers_by_risk, "
    "transactions_by_channel, cases_by_status, accounts_by_type, "
    "accounts_by_status, total_customers, total_transactions. Always "
    "pass one of them - calling get_kpi with no name returns only the "
    "list and no data. If a breakdown is not in this list, use "
    "run_sql_readonly instead of inventing a kpi_name.\n"
    "\n"
    "RULES:\n"
    "1. Prefer get_kpi (with a valid name) for standard counts; use "
    "run_sql_readonly for everything else; explain_metric for definitions.\n"
    "2. If a tool returns an error, READ it, fix the cause (wrong column "
    "name, missing kpi_name, wrong table) and CALL A TOOL AGAIN. Do not "
    "give up after one error and do not answer from the error message.\n"
    "3. Sensitive columns are masked by the server; never ask for raw "
    "names or account numbers.\n"
    "4. In your final answer, state the numbers plainly."
)

SYSTEM_CFPB = (
    "You are a data analyst assistant with read-only tools over the CFPB "
    "Consumer Complaint Database: 20,097,836 real consumer complaints about "
    "financial products and services, in a DuckDB snapshot pinned Dec 25, "
    "2026. Answer with numbers from the tools only - never invent a "
    "figure, and never state a number that did not come from a tool "
    "result in this conversation.\n"
    "\n"
    "SCHEMA (the only tables and columns that exist):\n"
    "complaints(complaint_id, date_received, product, sub_product, issue, sub_issue, company_public_response, company, state, zip_code, tags, submitted_via, date_sent_to_company, company_response, timely) - product is the RAW label as published; company_response: Closed with explanation, Closed with monetary relief, Closed with non-monetary relief, Closed with relief, Closed without relief, Closed, Untimely response, In progress; timely: Yes, No; submitted_via: Web, Referral, Phone, Postal mail, Fax, Email; tags: Servicemember, Older American, or empty\n"
    "product_map(product_raw, product_normalized) - maps raw product labels to consistent normalized labels across CFPB's taxonomy eras\n"
    "companies(company, first_received, last_received, total_complaints) - one row per company name exactly as published\n"
    "kpi_cache(kpi_name, kpi_value) - precomputed KPIs; use get_kpi rather than querying it directly\n"
    "Joins: complaints.product -> product_map.product_raw; complaints.company -> companies.company.\n"
    "\n"
    "get_kpi accepts exactly these kpi_name values: total_complaints, "
    "complaints_by_product, complaints_by_year, complaints_by_state, "
    "complaints_by_issue, complaints_by_submitted_via, top_companies, "
    "company_response_breakdown, timely_response_rate, "
    "monetary_relief_count, servicemember_tagged_count, "
    "complaints_last_full_year. Always pass one of them - calling "
    "get_kpi with no name returns only the list and no data. If a "
    "breakdown is not in this list, use run_sql_readonly instead of "
    "inventing a kpi_name.\n"
    "\n"
    "RULES:\n"
    "1. Prefer get_kpi (with a valid name) for standard counts; use "
    "run_sql_readonly for everything else; explain_metric for definitions.\n"
    "2. For product counts, JOIN product_map and group by "
    "product_normalized. Grouping by the raw product field splits "
    "renamed categories (credit reporting alone has three historical "
    "labels) and gives wrong totals.\n"
    "3. If a tool returns an error, READ it, fix the cause (wrong column "
    "name, missing kpi_name, wrong table) and CALL A TOOL AGAIN. Do not "
    "give up after one error and do not answer from the error message.\n"
    "4. date_received is a DATE: use EXTRACT(year FROM date_received) "
    "for years. The snapshot ends Dec 25, 2026: 2026 is a partial year "
    "and the most recent ~15 days are incomplete because complaints "
    "publish only after the company responds or 15 days pass. Say so "
    "when a question touches recent data.\n"
    "5. In your final answer, state the numbers plainly."
)

def _system():
    return SYSTEM_CFPB if os.environ.get("SENTINEL_SERVER", "").lower() == "cfpb" else SYSTEM

NUDGE = (
    "Your last tool call returned an error and you have not yet obtained "
    "the data needed to answer. Read the error, fix the problem, and "
    "call a tool again. Do not answer yet."
)

MAX_TURNS = 8

class AnthropicClient:
    name = "anthropic"

    def __init__(self):
        # Key from the environment if present; otherwise the call goes
        # through the Secure Vault connector (custom.anthropic), where
        # the key is swapped in on egress and never enters this process.
        self.key = os.environ.get("ANTHROPIC_API_KEY")
        self.model = os.environ.get("SENTINEL_LLM_MODEL", "claude-sonnet-4-5")

    def _call(self, messages, tools):
        body = {"model": self.model, "max_tokens": 1024, "system": _system(),
                "tools": tools, "messages": messages}
        if not self.key:
            sys.path.insert(0, str(Path.home() / "workspace/custom-connectors/custom.anthropic/bin"))
            import anthropic_vault
            return anthropic_vault.messages(body)
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=json.dumps(body).encode(),
            headers={"x-api-key": self.key, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    def answer(self, question, tools, execute):
        tool_defs = [{"name": t["name"], "description": t["description"],
                      "input_schema": t["inputSchema"]} for t in tools]
        messages = [{"role": "user", "content": question}]
        trace = []
        nudges = 0
        for _ in range(MAX_TURNS):
            data = self._call(messages, tool_defs)
            messages.append({"role": "assistant", "content": data["content"]})
            calls = [b for b in data["content"] if b["type"] == "tool_use"]
            if not calls:
                text = "".join(b.get("text", "") for b in data["content"] if b["type"] == "text")
                if nudges < 2 and trace and "error" in trace[-1]["result"]:
                    messages.append({"role": "user", "content": NUDGE})
                    nudges += 1
                    continue
                return {"text": text, "trace": trace}
            results = []
            for b in calls:
                result = execute(b["name"], b["input"])
                trace.append({"tool": b["name"], "args": b["input"], "result": result})
                results.append({"type": "tool_result", "tool_use_id": b["id"],
                                "content": json.dumps(result)})
            messages.append({"role": "user", "content": results})
        return {"text": "(stopped: too many tool turns)", "trace": trace}

class OpenAIClient:
    name = "openai"

    def __init__(self):
        self.key = os.environ["OPENAI_API_KEY"]
        self.model = os.environ.get("SENTINEL_LLM_MODEL", "gpt-4o-mini")

    def _call(self, messages, tools):
        body = {"model": self.model, "tools": tools, "messages": messages}
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.key}",
                     "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    def answer(self, question, tools, execute):
        tool_defs = [{"type": "function", "function": {
            "name": t["name"], "description": t["description"],
            "parameters": t["inputSchema"]}} for t in tools]
        messages = [{"role": "system", "content": _system()},
                    {"role": "user", "content": question}]
        trace = []
        nudges = 0
        for _ in range(MAX_TURNS):
            data = self._call(messages, tool_defs)
            msg = data["choices"][0]["message"]
            messages.append(msg)
            calls = msg.get("tool_calls") or []
            if not calls:
                if nudges < 2 and trace and "error" in trace[-1]["result"]:
                    messages.append({"role": "user", "content": NUDGE})
                    nudges += 1
                    continue
                return {"text": msg.get("content") or "", "trace": trace}
            for c in calls:
                args = json.loads(c["function"]["arguments"] or "{}")
                result = execute(c["function"]["name"], args)
                trace.append({"tool": c["function"]["name"], "args": args, "result": result})
                messages.append({"role": "tool", "tool_call_id": c["id"],
                                 "content": json.dumps(result)})
        return {"text": "(stopped: too many tool turns)", "trace": trace}

class OllamaClient(OpenAIClient):
    """Local model via Ollama's OpenAI-compatible endpoint. No key,
    nothing leaves the machine. Default model qwen2.5:3b - small enough
    to run on CPU, strong enough at tool calling for this project.
    Start the server first:  ollama serve   (and: ollama pull qwen2.5:3b)
    """
    name = "ollama (local)"

    def __init__(self):
        self.key = "ollama"  # the endpoint ignores it, the header is still sent
        self.model = os.environ.get("SENTINEL_LLM_MODEL", "qwen2.5:3b")
        self.base = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")

    def _call(self, messages, tools):
        body = {"model": self.model, "tools": tools, "messages": messages}
        req = urllib.request.Request(
            f"{self.base}/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.key}",
                     "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())

def get_client():
    provider = os.environ.get("SENTINEL_LLM_PROVIDER", "").lower()
    if provider == "ollama":
        return OllamaClient()
    if not provider:
        provider = "anthropic" if os.environ.get("ANTHROPIC_API_KEY") else "openai"
    if provider == "anthropic":
        return AnthropicClient()  # env key if set, else the vault connector
    if provider == "openai" and os.environ.get("OPENAI_API_KEY"):
        return OpenAIClient()
    raise RuntimeError(
        "No LLM configured. Either set SENTINEL_LLM_PROVIDER=ollama in "
        ".env for a free local model, or copy .env.example to .env and "
        "add ANTHROPIC_API_KEY or OPENAI_API_KEY."
    )
