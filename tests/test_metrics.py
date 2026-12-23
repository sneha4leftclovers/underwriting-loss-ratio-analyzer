"""Unit tests for SQLite loss ratio metrics (multiple claims, status filter, zero premium)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
import pandas as pd

from src.clean_data import clean_claims, clean_policies
from src.load_db import load_star_schema
from src.run_queries import run_query_file, verify_sql_matches_clean_csv

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def test_multiple_claims_per_policy_no_premium_double_count(tmp_path: Path):
    """A single policy with 2 incurred claims + 1 rejected claim must count premium ONCE
    and exclude the rejected claim from incurred losses."""
    raw_pol = pd.DataFrame([
        {
            "policy_id": "POL-MULTI",
            "start_date": "2023-01-01",
            "end_date": "2024-01-01",
            "industry": "Construction",
            "region": "West",
            "broker": "Apex Broking",
            "product": "Workers Compensation",
            "sum_insured": 1_000_000,
            "premium": 100_000,
        },
        # Zero premium policy must be excluded by cleaning before reaching SQLite
        {
            "policy_id": "POL-ZERO",
            "start_date": "2023-01-01",
            "end_date": "2024-01-01",
            "industry": "Construction",
            "region": "West",
            "broker": "Apex Broking",
            "product": "Workers Compensation",
            "sum_insured": 1_000_000,
            "premium": 0,
        },
    ])
    raw_clm = pd.DataFrame([
        {
            "claim_id": "CLM-A",
            "policy_id": "POL-MULTI",
            "claim_date": "2023-02-01",
            "report_date": "2023-02-05",
            "amount": 40_000,
            "status": "Paid",
            "cause": "Bodily Injury",
        },
        {
            "claim_id": "CLM-B",
            "policy_id": "POL-MULTI",
            "claim_date": "2023-06-01",
            "report_date": "2023-06-10",
            "amount": 35_000,
            "status": "Open",
            "cause": "Property Damage",
        },
        {
            "claim_id": "CLM-REJECTED",
            "policy_id": "POL-MULTI",
            "claim_date": "2023-08-01",
            "report_date": "2023-08-03",
            "amount": 500_000,
            "status": "Rejected",
            "cause": "Fire & Allied",
        },
    ])

    pol_clean = clean_policies(raw_pol, [])
    clm_clean = clean_claims(raw_clm, pol_clean, [])

    pol_csv = tmp_path / "policies_clean.csv"
    clm_csv = tmp_path / "claims_clean.csv"
    db_path = tmp_path / "test.db"

    pol_clean.to_csv(pol_csv, index=False)
    clm_clean.to_csv(clm_csv, index=False)
    load_star_schema(policies_path=pol_csv, claims_path=clm_csv, db_path=db_path)

    conn = sqlite3.connect(db_path)
    try:
        ind_df = run_query_file(conn, SQL_DIR / "01_loss_ratio_by_industry.sql")
        yr_df = run_query_file(conn, SQL_DIR / "06_yearly_trend.sql")
    finally:
        conn.close()

    assert len(ind_df) == 1
    row = ind_df.iloc[0]
    assert int(row["policy_count"]) == 1
    # Earned premium must be 100,000 (NOT 200,000 or 300,000 from join fan-out)
    assert float(row["earned_premium_inr"]) == 100_000.0
    # Only Paid + Open counted (Rejected 500,000 excluded)
    assert int(row["incurred_claims_count"]) == 2
    assert float(row["incurred_claims_inr"]) == 75_000.0
    assert float(row["loss_ratio_pct"]) == 75.0

    assert int(yr_df.iloc[0]["policy_year"]) == 2023
    assert float(yr_df.iloc[0]["loss_ratio_pct"]) == 75.0


def test_real_db_reconciles_with_clean_csvs():
    """Verify all 5 portfolio-level SQL queries match clean CSV totals exactly."""
    report = verify_sql_matches_clean_csv()
    for name, check in report["checks"].items():
        assert check["match"] is True, f"SQL query {name} did not reconcile with clean CSVs: {check}"
