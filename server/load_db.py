"""Load the Session 1 CSVs into a local SQLite database.

SQLite is the Session 2 choice: zero setup, single file, and the same
SQL the Postgres schema in ../schema.sql describes. The MCP layer only
ever opens this file read-only.

Run:  .venv/bin/python server/load_db.py
"""
import csv
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "sentinel.db"
DATA = ROOT / "data"

TABLES = {
    "customers": ["customer_id", "full_name", "segment", "country", "onboarded_date", "risk_rating"],
    "accounts": ["account_id", "customer_id", "account_number", "account_type", "opened_date", "status"],
    "transactions": ["txn_id", "account_id", "txn_date", "amount", "direction", "channel", "counterparty", "counterparty_country"],
    "alerts": ["alert_id", "account_id", "rule_name", "alert_date", "amount_flagged", "disposition"],
    "cases": ["case_id", "alert_id", "opened_date", "status", "analyst_note"],
}

DDL = """
CREATE TABLE customers (customer_id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, segment TEXT NOT NULL, country TEXT NOT NULL, onboarded_date TEXT NOT NULL, risk_rating TEXT NOT NULL);
CREATE TABLE accounts (account_id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(customer_id), account_number TEXT NOT NULL, account_type TEXT NOT NULL, opened_date TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE transactions (txn_id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES accounts(account_id), txn_date TEXT NOT NULL, amount REAL NOT NULL, direction TEXT NOT NULL, channel TEXT NOT NULL, counterparty TEXT NOT NULL, counterparty_country TEXT NOT NULL);
CREATE TABLE alerts (alert_id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES accounts(account_id), rule_name TEXT NOT NULL, alert_date TEXT NOT NULL, amount_flagged REAL NOT NULL, disposition TEXT NOT NULL);
CREATE TABLE cases (case_id INTEGER PRIMARY KEY, alert_id INTEGER NOT NULL REFERENCES alerts(alert_id), opened_date TEXT NOT NULL, status TEXT NOT NULL, analyst_note TEXT);
CREATE INDEX idx_txn_account ON transactions(account_id);
CREATE INDEX idx_alerts_account ON alerts(account_id);
"""

def main():
    if DB.exists():
        DB.unlink()
    conn = sqlite3.connect(DB)
    conn.executescript(DDL)
    for table, cols in TABLES.items():
        with open(DATA / f"{table}.csv", newline="") as f:
            rows = list(csv.reader(f))
        conn.executemany(
            f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
            rows,
        )
        print(f"{table}: {len(rows)} rows")
    conn.commit()
    conn.close()
    print(f"Wrote {DB}")

if __name__ == "__main__":
    main()
