# CFPB Vintage Pin — Session 2 (Dec 25, 2026)

This snapshot is the frozen dataset for all CFPB eval gold answers
(CFPB-UPGRADE-PLAN.md section 3.3). Gold answers must be computed from this
exact snapshot, never from a re-download.

| Field | Value |
|---|---|
| Source URL | https://files.consumerfinance.gov/ccdb/complaints.csv.zip |
| Download started (UTC) | 2026-12-25T19:02:23Z |
| ZIP Last-Modified header | Fri, 25 Dec 2026 10:16:09 GMT |
| ZIP size | 382,640,597 bytes |
| ZIP SHA-256 | 4ca3f157ce0e35d1cb496e23cac2c885059e9b152333e3239b3dc8e7c3d49b2c |
| CSV member | complaints.csv |
| CSV size | 6,106,970,895 bytes |
| CSV SHA-256 | 17c2a76286b8b4c3abbf570ce2354c35a19a3989f6e6faaffdf8961a7fb26f85 |
| CFPB API total on download day | 20,097,836 (hits.total, re-fetched Dec 25, 2026) |
| Rows loaded into DuckDB | 20,097,836 (drift vs API total: 0) |
| DuckDB file | cfpb.duckdb, 530,067,456 bytes on disk |
| DuckDB version | 2.0.1 (venv at cfpb-data/.venv) |
| Loader | cfpb-data/load_cfpb.py (rebuilds cfpb.duckdb from complaints.csv) |
