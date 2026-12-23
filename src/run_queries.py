"""Execute all 8 SQL queries in /sql and reconcile SQL totals against clean CSVs."""

from __future__ import annotations

import sqlite3
from pathlib import Path
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
SQL_DIR = ROOT_DIR / "sql"
CLEAN_DIR = ROOT_DIR / "data" / "clean"
DB_PATH = ROOT_DIR / "data" / "underwriting.db"


def run_query_file(conn: sqlite3.Connection, sql_path: Path) -> pd.DataFrame:
    sql = sql_path.read_text(encoding="utf-8")
    return pd.read_sql_query(sql, conn)


def run_all_queries(db_path: Path = DB_PATH) -> dict[str, pd.DataFrame]:
    results: dict[str, pd.DataFrame] = {}
    conn = sqlite3.connect(db_path)
    try:
        for sql_file in sorted(SQL_DIR.glob("*.sql")):
            results[sql_file.stem] = run_query_file(conn, sql_file)
    finally:
        conn.close()
    return results


def verify_sql_matches_clean_csv(db_path: Path = DB_PATH) -> dict[str, dict]:
    """Compare SQL query totals against cleaned CSV totals to confirm zero double-counting."""
    pol_csv = pd.read_csv(CLEAN_DIR / "policies_clean.csv")
    clm_csv = pd.read_csv(CLEAN_DIR / "claims_clean.csv")
    inc_csv = clm_csv[clm_csv["is_incurred"] == 1]

    expected = {
        "policy_count": int(len(pol_csv)),
        "earned_premium_inr": round(float(pol_csv["earned_premium"].sum()), 2),
        "incurred_claims_count": int(len(inc_csv)),
        "incurred_claims_inr": round(float(inc_csv["incurred_amount"].sum()), 2),
        "loss_ratio_pct": round(100.0 * float(inc_csv["incurred_amount"].sum()) / float(pol_csv["earned_premium"].sum()), 2),
    }

    results = run_all_queries(db_path)
    report: dict[str, dict] = {"expected_csv": expected, "checks": {}}

    for name in [
        "01_loss_ratio_by_industry",
        "02_loss_ratio_by_region",
        "03_loss_ratio_by_broker",
        "06_yearly_trend",
        "08_segment_matrix",
    ]:
        df = results[name]
        sql_pol = int(df["policy_count"].sum())
        sql_prem = round(float(df["earned_premium_inr"].sum()), 2)
        sql_cnt = int(df["incurred_claims_count"].sum())
        sql_inc = round(float(df["incurred_claims_inr"].sum()), 2)
        sql_lr = round(100.0 * sql_inc / sql_prem, 2)

        match = (
            sql_pol == expected["policy_count"]
            and abs(sql_prem - expected["earned_premium_inr"]) < 0.10
            and sql_cnt == expected["incurred_claims_count"]
            and abs(sql_inc - expected["incurred_claims_inr"]) < 0.10
            and abs(sql_lr - expected["loss_ratio_pct"]) < 0.01
        )
        report["checks"][name] = {
            "policy_count": sql_pol,
            "earned_premium_inr": sql_prem,
            "incurred_claims_count": sql_cnt,
            "incurred_claims_inr": sql_inc,
            "loss_ratio_pct": sql_lr,
            "match": match,
        }

    return report


if __name__ == "__main__":
    results = run_all_queries()
    print("=== SQL Query Reconciliation vs Clean CSVs ===")
    rec = verify_sql_matches_clean_csv()
    exp = rec["expected_csv"]
    print(
        f"Expected (clean CSVs): policies={exp['policy_count']:,} | "
        f"earned_premium=₹{exp['earned_premium_inr']:,.2f} | "
        f"incurred_claims={exp['incurred_claims_count']:,} | "
        f"incurred_amt=₹{exp['incurred_claims_inr']:,.2f} | "
        f"loss_ratio={exp['loss_ratio_pct']:.2f}%"
    )
    for qname, vals in rec["checks"].items():
        status = "MATCH" if vals["match"] else "MISMATCH"
        print(
            f"  [{status}] {qname:28s}: policies={vals['policy_count']:,} | "
            f"earned_premium=₹{vals['earned_premium_inr']:,.2f} | "
            f"incurred_claims={vals['incurred_claims_count']:,} | "
            f"incurred_amt=₹{vals['incurred_claims_inr']:,.2f} | "
            f"LR={vals['loss_ratio_pct']:.2f}%"
        )

    print("\n=== 01. Loss Ratio by Industry ===")
    print(results["01_loss_ratio_by_industry"].to_string(index=False))

    print("\n=== 06. Yearly Trend (by Policy Year) ===")
    print(results["06_yearly_trend"].to_string(index=False))

    print("\n=== 08. Top 5 Worst Segments (Industry x Region) ===")
    print(results["08_segment_matrix"].head(5).to_string(index=False))

    print("\n=== 03. Loss Ratio by Broker ===")
    print(results["03_loss_ratio_by_broker"].to_string(index=False))
