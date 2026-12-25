-- SentinelMCP synthetic banking schema (PostgreSQL)
-- Five tables: customers, accounts, transactions, alerts, cases.
-- Sensitive columns (full_name, account_number) exist so the MCP layer
-- can demonstrate masking; the agent never sees raw values.

CREATE TABLE customers (
    customer_id     INTEGER PRIMARY KEY,
    full_name       TEXT NOT NULL,
    segment         TEXT NOT NULL CHECK (segment IN ('Retail','Small Business','Commercial','Private')),
    country         TEXT NOT NULL,
    onboarded_date  DATE NOT NULL,
    risk_rating     TEXT NOT NULL CHECK (risk_rating IN ('Low','Medium','High'))
);

CREATE TABLE accounts (
    account_id      INTEGER PRIMARY KEY,
    customer_id     INTEGER NOT NULL REFERENCES customers(customer_id),
    account_number  TEXT NOT NULL,
    account_type    TEXT NOT NULL CHECK (account_type IN ('Checking','Savings','Business')),
    opened_date     DATE NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('Active','Dormant','Closed'))
);

CREATE TABLE transactions (
    txn_id          BIGINT PRIMARY KEY,
    account_id      INTEGER NOT NULL REFERENCES accounts(account_id),
    txn_date        TIMESTAMP NOT NULL,
    amount          NUMERIC(12,2) NOT NULL,
    direction       TEXT NOT NULL CHECK (direction IN ('Credit','Debit')),
    channel         TEXT NOT NULL CHECK (channel IN ('ACH','Wire','Cash','Card','Internal')),
    counterparty    TEXT NOT NULL,
    counterparty_country TEXT NOT NULL
);

CREATE TABLE alerts (
    alert_id        INTEGER PRIMARY KEY,
    account_id      INTEGER NOT NULL REFERENCES accounts(account_id),
    rule_name       TEXT NOT NULL,
    alert_date      DATE NOT NULL,
    amount_flagged  NUMERIC(12,2) NOT NULL,
    disposition     TEXT NOT NULL CHECK (disposition IN ('Closed - No Issue','Escalated','Under Review'))
);

CREATE TABLE cases (
    case_id         INTEGER PRIMARY KEY,
    alert_id        INTEGER NOT NULL REFERENCES alerts(alert_id),
    opened_date     DATE NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('Open','SAR Filed','Closed')),
    analyst_note    TEXT
);

CREATE INDEX idx_txn_account ON transactions(account_id);
CREATE INDEX idx_txn_date ON transactions(txn_date);
CREATE INDEX idx_alerts_account ON alerts(account_id);
