#!/usr/bin/env python3
"""Session 2 data build: load the pinned CFPB bulk CSV into DuckDB.

Builds, in cfpb.duckdb (this directory):
  complaints   - fact table, one row per complaint (snake_case columns)
  product_map  - product_raw -> product_normalized (taxonomy-era merges)
  companies    - company dimension (first/last received, total complaints)
  kpi_cache    - the 12 draft KPIs from CFPB-UPGRADE-PLAN.md section 3.2,
                 materialized at load time

Does NOT touch the banking sentinel.db or any server/agent code.
Run with the venv python: .venv/bin/python load_cfpb.py
"""
import json
import os
import sys

import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
CSV = os.path.join(HERE, "complaints.csv")
DB = os.path.join(HERE, "cfpb.duckdb")

# Taxonomy-era merges (product_raw -> product_normalized). The credit-reporting
# merge is mandated by CFPB-UPGRADE-PLAN.md 1.5/2.2. The remaining merges were
# chosen after checking each raw product's date range in the loaded data
# (see DATA-BUILD.md): renamed categories have non-overlapping eras, and the
# modern name is used as the normalized label. Categories that were retired
# without a 1:1 successor are deliberately left unmerged:
#   - "Consumer Loan" (retired 2017-04-21, split across successors)
#   - "Credit card" / "Credit card or prepaid card" / "Prepaid card":
#     separate products until 2017-04-24, merged into the combined label
#     2017-2023, then split back into two products from 2023-08-25. A
#     merge-then-split has no clean 1:1 mapping, so all three stay as-is.
ERA_MERGES = {
    "Credit reporting, credit repair services, or other personal consumer reports":
        "Credit reporting or other personal consumer reports",
    "Credit reporting":
        "Credit reporting or other personal consumer reports",
    "Bank account or service":
        "Checking or savings account",
    "Money transfers":
        "Money transfer, virtual currency, or money service",
    "Virtual currency":
        "Money transfer, virtual currency, or money service",
    "Payday loan":
        "Payday loan, title loan, personal loan, or advance loan",
    "Payday loan, title loan, or personal loan":
        "Payday loan, title loan, personal loan, or advance loan",
}


def main() -> None:
    if os.path.exists(DB):
        os.remove(DB)
    con = duckdb.connect(DB)
    con.execute("SET threads = 4")

    print("loading complaints ...", flush=True)
    con.execute(
        """
        CREATE TABLE complaints AS
        SELECT
            CAST("Complaint ID" AS BIGINT)              AS complaint_id,
            CAST("Date received" AS DATE)                AS date_received,
            "Product"                                    AS product,
            nullif("Sub-product", '')                    AS sub_product,
            nullif("Issue", '')                          AS issue,
            nullif("Sub-issue", '')                      AS sub_issue,
            nullif("Company public response", '')        AS company_public_response,
            "Company"                                    AS company,
            nullif("State", '')                          AS state,
            nullif("ZIP code", '')                       AS zip_code,
            nullif("Tags", '')                           AS tags,
            nullif("Submitted via", '')                  AS submitted_via,
            CAST(nullif("Date sent to company", '') AS DATE) AS date_sent_to_company,
            nullif("Company response to consumer", '')   AS company_response,
            nullif("Timely response?", '')              AS timely
        FROM read_csv(?, header = true, quote = '"', escape = '"', columns = {
            'Date received': 'VARCHAR', 'Product': 'VARCHAR',
            'Sub-product': 'VARCHAR', 'Issue': 'VARCHAR',
            'Sub-issue': 'VARCHAR', 'Company public response': 'VARCHAR',
            'Company': 'VARCHAR', 'State': 'VARCHAR', 'ZIP code': 'VARCHAR',
            'Tags': 'VARCHAR', 'Submitted via': 'VARCHAR',
            'Date sent to company': 'VARCHAR',
            'Company response to consumer': 'VARCHAR',
            'Timely response?': 'VARCHAR', 'Complaint ID': 'VARCHAR'})
        """,
        [CSV],
    )
    con.execute("ALTER TABLE complaints ADD PRIMARY KEY (complaint_id)")

    print("building product_map ...", flush=True)
    con.execute(
        """
        CREATE TABLE product_map AS
        SELECT DISTINCT product AS product_raw, product AS product_normalized
        FROM complaints
        """
    )
    for raw, normalized in ERA_MERGES.items():
        con.execute(
            "UPDATE product_map SET product_normalized = ? WHERE product_raw = ?",
            [normalized, raw],
        )

    print("building companies ...", flush=True)
    con.execute(
        """
        CREATE TABLE companies AS
        SELECT company,
               min(date_received) AS first_received,
               max(date_received) AS last_received,
               count(*)           AS total_complaints
        FROM complaints
        GROUP BY company
        """
    )

    print("building kpi_cache ...", flush=True)
    con.execute("CREATE TABLE kpi_cache (kpi_name VARCHAR, kpi_value VARCHAR)")

    def cache(name: str, sql: str, multi: bool = False) -> None:
        rows = con.execute(sql).fetchall()
        if multi:
            value = json.dumps([list(r) for r in rows], default=str)
        else:
            value = str(rows[0][0])
        con.execute("INSERT INTO kpi_cache VALUES (?, ?)", [name, value])

    cache("total_complaints", "SELECT count(*) FROM complaints")
    cache(
        "complaints_by_product",
        """SELECT p.product_normalized, count(*)
           FROM complaints c JOIN product_map p ON c.product = p.product_raw
           GROUP BY 1 ORDER BY 2 DESC""",
        multi=True,
    )
    cache(
        "complaints_by_year",
        """SELECT year(date_received), count(*) FROM complaints
           GROUP BY 1 ORDER BY 1""",
        multi=True,
    )
    cache(
        "top_companies",
        """SELECT company, count(*) FROM complaints
           GROUP BY 1 ORDER BY 2 DESC LIMIT 10""",
        multi=True,
    )
    cache(
        "timely_response_rate",
        """SELECT round(100.0 * sum(CASE WHEN timely = 'Yes' THEN 1 ELSE 0 END)
                        / count(*), 2)
           FROM complaints WHERE timely IS NOT NULL""",
    )
    cache(
        "complaints_by_state",
        """SELECT state, count(*) FROM complaints WHERE state IS NOT NULL
           GROUP BY 1 ORDER BY 2 DESC LIMIT 10""",
        multi=True,
    )
    cache(
        "complaints_by_submitted_via",
        """SELECT submitted_via, count(*) FROM complaints
           WHERE submitted_via IS NOT NULL GROUP BY 1 ORDER BY 2 DESC""",
        multi=True,
    )
    cache(
        "company_response_breakdown",
        """SELECT company_response, count(*) FROM complaints
           WHERE company_response IS NOT NULL GROUP BY 1 ORDER BY 2 DESC""",
        multi=True,
    )
    cache(
        "monetary_relief_count",
        """SELECT count(*) FROM complaints
           WHERE company_response = 'Closed with monetary relief'""",
    )
    cache(
        "complaints_by_issue",
        """SELECT issue, count(*) FROM complaints WHERE issue IS NOT NULL
           GROUP BY 1 ORDER BY 2 DESC LIMIT 10""",
        multi=True,
    )
    cache(
        "servicemember_tagged_count",
        "SELECT count(*) FROM complaints WHERE tags LIKE '%Servicemember%'",
    )
    # Last full calendar year = year before the vintage year (recent weeks of
    # the current year are structurally incomplete, plan 1.6).
    cache(
        "complaints_last_full_year",
        """SELECT count(*) FROM complaints
           WHERE year(date_received) =
                 (SELECT year(max(date_received)) - 1 FROM complaints)""",
    )

    n = con.execute("SELECT count(*) FROM complaints").fetchone()[0]
    print(f"done. complaints rows = {n:,}")
    con.close()


if __name__ == "__main__":
    sys.exit(main())
