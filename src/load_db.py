"""Load cleaned policies and claims into a SQLite star schema (data/underwriting.db).

Schema:
- Dimensions: dim_industry, dim_region, dim_broker, dim_product, dim_date
- Facts:      fact_policies, fact_claims

Claim status treatment:
- fact_claims retains all cleaned claims (Paid, Open, Rejected) with is_incurred flag:
    Paid -> 1, Open -> 1, Rejected -> 0
- All loss ratio, frequency, and severity queries filter to is_incurred = 1 and
  aggregate claims per policy before joining to fact_policies so earned_premium
  is never double-counted.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
CLEAN_DIR = ROOT_DIR / "data" / "clean"
DB_PATH = ROOT_DIR / "data" / "underwriting.db"


def _build_dim(series: pd.Series, id_col: str, name_col: str) -> pd.DataFrame:
    values = sorted(series.dropna().unique().tolist())
    return pd.DataFrame({
        id_col: range(1, len(values) + 1),
        name_col: values,
    })


def _build_dim_date(policies: pd.DataFrame, claims: pd.DataFrame) -> pd.DataFrame:
    date_cols = [
        pd.to_datetime(policies["start_date"]),
        pd.to_datetime(policies["end_date"]),
        pd.to_datetime(claims["claim_date"]),
        pd.to_datetime(claims["report_date"], errors="coerce").dropna(),
    ]
    all_dates = pd.Series(pd.concat(date_cols).unique()).sort_values().reset_index(drop=True)
    return pd.DataFrame({
        "date_key": all_dates.dt.strftime("%Y-%m-%d"),
        "year": all_dates.dt.year.astype(int),
        "quarter": all_dates.dt.quarter.astype(int),
        "month": all_dates.dt.month.astype(int),
        "month_name": all_dates.dt.strftime("%b"),
    })


def load_star_schema(
    policies_path: Path = CLEAN_DIR / "policies_clean.csv",
    claims_path: Path = CLEAN_DIR / "claims_clean.csv",
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """Create and populate the SQLite star schema. Returns table row counts."""
    policies = pd.read_csv(policies_path)
    claims = pd.read_csv(claims_path)

    dim_industry = _build_dim(policies["industry"], "industry_id", "industry_name")
    dim_region = _build_dim(policies["region"], "region_id", "region_name")
    dim_broker = _build_dim(policies["broker"], "broker_id", "broker_name")
    dim_product = _build_dim(policies["product"], "product_id", "product_name")
    dim_date = _build_dim_date(policies, claims)

    ind_map = dict(zip(dim_industry["industry_name"], dim_industry["industry_id"]))
    reg_map = dict(zip(dim_region["region_name"], dim_region["region_id"]))
    brk_map = dict(zip(dim_broker["broker_name"], dim_broker["broker_id"]))
    prd_map = dict(zip(dim_product["product_name"], dim_product["product_id"]))

    fact_policies = pd.DataFrame({
        "policy_id": policies["policy_id"],
        "start_date": policies["start_date"],
        "end_date": policies["end_date"],
        "policy_year": policies["policy_year"].astype(int),
        "policy_days": policies["policy_days"].astype(int),
        "industry_id": policies["industry"].map(ind_map).astype(int),
        "region_id": policies["region"].map(reg_map).astype(int),
        "broker_id": policies["broker"].map(brk_map).astype(int),
        "product_id": policies["product"].map(prd_map).astype(int),
        "sum_insured": policies["sum_insured"].astype(float),
        "premium": policies["premium"].astype(float),
        "earned_premium": policies["earned_premium"].astype(float),
    })

    fact_claims = pd.DataFrame({
        "claim_id": claims["claim_id"],
        "policy_id": claims["policy_id"],
        "claim_date": claims["claim_date"],
        "report_date": claims["report_date"],
        "amount": claims["amount"].astype(float),
        "status": claims["status"],
        "cause": claims["cause"],
        "is_incurred": claims["is_incurred"].astype(int),
        "incurred_amount": claims["incurred_amount"].astype(float),
    })

    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")

        conn.executescript("""
            CREATE TABLE dim_industry (
                industry_id INTEGER PRIMARY KEY,
                industry_name TEXT NOT NULL UNIQUE
            );
            CREATE TABLE dim_region (
                region_id INTEGER PRIMARY KEY,
                region_name TEXT NOT NULL UNIQUE
            );
            CREATE TABLE dim_broker (
                broker_id INTEGER PRIMARY KEY,
                broker_name TEXT NOT NULL UNIQUE
            );
            CREATE TABLE dim_product (
                product_id INTEGER PRIMARY KEY,
                product_name TEXT NOT NULL UNIQUE
            );
            CREATE TABLE dim_date (
                date_key TEXT PRIMARY KEY,
                year INTEGER NOT NULL,
                quarter INTEGER NOT NULL,
                month INTEGER NOT NULL,
                month_name TEXT NOT NULL
            );
            CREATE TABLE fact_policies (
                policy_id TEXT PRIMARY KEY,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                policy_year INTEGER NOT NULL,
                policy_days INTEGER NOT NULL,
                industry_id INTEGER NOT NULL,
                region_id INTEGER NOT NULL,
                broker_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                sum_insured REAL NOT NULL,
                premium REAL NOT NULL,
                earned_premium REAL NOT NULL,
                FOREIGN KEY (start_date) REFERENCES dim_date(date_key),
                FOREIGN KEY (industry_id) REFERENCES dim_industry(industry_id),
                FOREIGN KEY (region_id) REFERENCES dim_region(region_id),
                FOREIGN KEY (broker_id) REFERENCES dim_broker(broker_id),
                FOREIGN KEY (product_id) REFERENCES dim_product(product_id)
            );
            CREATE TABLE fact_claims (
                claim_id TEXT PRIMARY KEY,
                policy_id TEXT NOT NULL,
                claim_date TEXT NOT NULL,
                report_date TEXT,
                amount REAL NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('Paid', 'Open', 'Rejected')),
                cause TEXT NOT NULL,
                is_incurred INTEGER NOT NULL CHECK (is_incurred IN (0, 1)),
                incurred_amount REAL NOT NULL,
                FOREIGN KEY (policy_id) REFERENCES fact_policies(policy_id),
                FOREIGN KEY (claim_date) REFERENCES dim_date(date_key)
            );
            CREATE INDEX idx_fact_claims_policy_id ON fact_claims(policy_id);
            CREATE INDEX idx_fact_claims_incurred ON fact_claims(is_incurred);
            CREATE INDEX idx_fact_policies_year ON fact_policies(policy_year);
        """)

        dim_industry.to_sql("dim_industry", conn, if_exists="append", index=False)
        dim_region.to_sql("dim_region", conn, if_exists="append", index=False)
        dim_broker.to_sql("dim_broker", conn, if_exists="append", index=False)
        dim_product.to_sql("dim_product", conn, if_exists="append", index=False)
        dim_date.to_sql("dim_date", conn, if_exists="append", index=False)
        fact_policies.to_sql("fact_policies", conn, if_exists="append", index=False)
        fact_claims.to_sql("fact_claims", conn, if_exists="append", index=False)
        conn.commit()

        counts = {}
        for tbl in [
            "dim_industry", "dim_region", "dim_broker", "dim_product",
            "dim_date", "fact_policies", "fact_claims",
        ]:
            counts[tbl] = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
    finally:
        conn.close()

    return counts


if __name__ == "__main__":
    counts = load_star_schema()
    print(f"Loaded SQLite star schema -> {DB_PATH}")
    for table, count in counts.items():
        print(f"  {table:16s}: {count:6,d} rows")
