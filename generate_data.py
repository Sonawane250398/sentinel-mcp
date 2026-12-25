"""Generate the SentinelMCP synthetic banking dataset.

Writes five CSVs into data/ that load into the schema in schema.sql.
Behavior is seeded so results are reproducible. Most customers behave
normally; a small set carries planted patterns the alert rules catch:
structuring (repeated cash deposits just under 10,000), velocity spikes,
and high-risk counterparty countries. Alerts and cases are derived from
the transactions with simple rules, the way a monitoring system would
raise them, so the evaluation questions have verifiable answers.

Run:  python3 generate_data.py
"""

import csv
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(42)
OUT = Path(__file__).parent / "data"
OUT.mkdir(exist_ok=True)

FIRST = ["Aarav", "Meera", "John", "Priya", "Carlos", "Fatima", "David",
         "Anita", "Michael", "Sara", "Raj", "Elena", "Tom", "Nadia",
         "Chris", "Lena", "Omar", "Julia", "Sam", "Ines"]
LAST = ["Sharma", "Patel", "Smith", "Khan", "Garcia", "Johnson", "Ali",
        "Brown", "Kaur", "Lopez", "Kim", "Novak", "Reed", "Haddad",
        "Fox", "Berg", "Shah", "Rios", "Day", "Marsh"]
COUNTRIES = ["US", "US", "US", "US", "CA", "GB", "IN", "AE", "MX", "DE"]
HIGH_RISK = ["IR", "KP", "SY", "CU"]
SEGMENTS = ["Retail", "Retail", "Retail", "Small Business", "Commercial", "Private"]
COUNTERPARTIES = ["Payroll - Employer", "Utility Co", "Grocery Store",
                  "Landlord", "Supplier Ltd", "Marketplace Payout",
                  "Family Transfer", "Vendor Services", "Rent Payment",
                  "Online Retailer"]

START = date(2025, 1, 1)
DAYS = 180

customers, accounts, txns = [], [], []
alerts, cases = [], []
txn_id = 0


def add_txn(account_id, when, amount, direction, channel, cp, cp_country):
    global txn_id
    txn_id += 1
    txns.append([txn_id, account_id, when.isoformat(), round(amount, 2),
                 direction, channel, cp, cp_country])


# --- customers and accounts -------------------------------------------------
n_customers = 300
for cid in range(1, n_customers + 1):
    seg = random.choice(SEGMENTS)
    risk = random.choices(["Low", "Medium", "High"], weights=[70, 22, 8])[0]
    onboarded = START - timedelta(days=random.randint(30, 1500))
    customers.append([cid, f"{random.choice(FIRST)} {random.choice(LAST)}",
                      seg, random.choice(COUNTRIES), onboarded.isoformat(), risk])
    for j in range(random.choice([1, 1, 1, 2])):
        aid = len(accounts) + 1
        accounts.append([aid, cid, f"ACCT-{100000 + aid}",
                         random.choice(["Checking", "Savings", "Business"]),
                         onboarded.isoformat(), "Active"])

account_ids = [a[0] for a in accounts]

# --- normal transaction behavior -------------------------------------------
for aid in account_ids:
    base = random.uniform(400, 4000)
    n = random.randint(20, 60)
    for _ in range(n):
        d = START + timedelta(days=random.randint(0, DAYS - 1))
        add_txn(aid, d, random.uniform(20, base),
                random.choice(["Credit", "Debit"]),
                random.choice(["ACH", "Card", "Internal"]),
                random.choice(COUNTERPARTIES), "US")

# --- planted pattern 1: structuring -----------------------------------------
structuring_accounts = random.sample(account_ids, 6)
for aid in structuring_accounts:
    for k in range(random.randint(4, 7)):
        d = START + timedelta(days=random.randint(0, DAYS - 8) + k)
        add_txn(aid, d, random.uniform(9200, 9900), "Credit", "Cash",
                "Cash Deposit - Branch", "US")

# --- planted pattern 2: velocity spike --------------------------------------
for aid in random.sample(account_ids, 5):
    burst_day = START + timedelta(days=random.randint(20, DAYS - 20))
    for k in range(15):
        add_txn(aid, burst_day + timedelta(days=k % 2),
                random.uniform(500, 2500), "Debit", "Wire",
                "Vendor Services", "US")

# --- planted pattern 3: high-risk counterparty country ----------------------
for aid in random.sample(account_ids, 4):
    for _ in range(random.randint(2, 4)):
        d = START + timedelta(days=random.randint(0, DAYS - 1))
        add_txn(aid, d, random.uniform(3000, 15000), "Credit", "Wire",
                "Overseas Transfer", random.choice(HIGH_RISK))

# --- alerts derived by simple monitoring rules ------------------------------
alert_id = 0
case_id = 0
by_account = {}
for t in txns:
    by_account.setdefault(t[1], []).append(t)

for aid, rows in by_account.items():
    cash_credits = [r for r in rows if r[5] == "Cash" and r[4] == "Credit"
                    and 9000 <= r[3] < 10000]
    if len(cash_credits) >= 3:
        alert_id += 1
        total = sum(r[3] for r in cash_credits)
        alerts.append([alert_id, aid, "Structuring - repeated cash under 10k",
                       cash_credits[-1][2][:10], round(total, 2), "Escalated"])
        case_id += 1
        cases.append([case_id, alert_id, cash_credits[-1][2][:10], "Open",
                      "Repeated cash credits just under the reporting threshold."])
    hr = [r for r in rows if r[7] in HIGH_RISK]
    if hr:
        alert_id += 1
        alerts.append([alert_id, aid, "High-risk jurisdiction counterparty",
                       hr[-1][2][:10], round(sum(r[3] for r in hr), 2),
                       random.choice(["Escalated", "Under Review"])])
    big = [r for r in rows if r[3] >= 20000]
    for r in big[:2]:
        alert_id += 1
        alerts.append([alert_id, aid, "Single transaction over 20k",
                       r[2][:10], r[3],
                       random.choice(["Closed - No Issue", "Under Review"])])

for name, rows in [("customers", customers), ("accounts", accounts),
                   ("transactions", txns), ("alerts", alerts),
                   ("cases", cases)]:
    with open(OUT / f"{name}.csv", "w", newline="") as f:
        csv.writer(f).writerows(rows)
    print(f"{name}: {len(rows)} rows")
