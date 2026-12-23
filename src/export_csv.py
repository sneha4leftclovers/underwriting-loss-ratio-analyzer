"""Export tidy CSVs from the SQLite star schema for Tableau Public."""

from __future__ import annotations

import sqlite3
from pathlib import Path
import pandas as pd

from src.run_queries import run_all_queries

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "data" / "underwriting.db"
EXPORTS_DIR = ROOT_DIR / "exports"

POLICY_SUMMARY_SQL = """
WITH policy_claims AS (
    SELECT
        policy_id,
        COUNT(claim_id) AS incurred_claims_count,
        SUM(incurred_amount) AS incurred_claims_inr
    FROM fact_claims
    WHERE is_incurred = 1
    GROUP BY policy_id
)
SELECT
    fp.policy_id,
    fp.start_date,
    fp.end_date,
    fp.policy_year,
    fp.policy_days,
    di.industry_name AS industry,
    dr.region_name AS region,
    db.broker_name AS broker,
    dpr.product_name AS product,
    ROUND(fp.sum_insured, 2) AS sum_insured_inr,
    ROUND(fp.premium, 2) AS premium_inr,
    ROUND(fp.earned_premium, 2) AS earned_premium_inr,
    COALESCE(pc.incurred_claims_count, 0) AS incurred_claims_count,
    ROUND(COALESCE(pc.incurred_claims_inr, 0.0), 2) AS incurred_claims_inr,
    CASE WHEN COALESCE(pc.incurred_claims_count, 0) > 0 THEN 1 ELSE 0 END AS has_incurred_claim
FROM fact_policies fp
JOIN dim_industry di ON fp.industry_id = di.industry_id
JOIN dim_region dr ON fp.region_id = dr.region_id
JOIN dim_broker db ON fp.broker_id = db.broker_id
JOIN dim_product dpr ON fp.product_id = dpr.product_id
LEFT JOIN policy_claims pc ON fp.policy_id = pc.policy_id
ORDER BY fp.policy_id;
"""


def export_tableau_csvs(db_path: Path = DB_PATH, exports_dir: Path = EXPORTS_DIR) -> dict[str, int]:
    """Export all 8 SQL query results plus a policy-level tidy table to exports/."""
    exports_dir.mkdir(parents=True, exist_ok=True)
    exported: dict[str, int] = {}

    query_results = run_all_queries(db_path)
    for name, df in query_results.items():
        # Strip numeric prefix for cleaner Tableau filenames
        clean_name = name.split("_", 1)[1] if name[:2].isdigit() and name[2] == "_" else name
        out_path = exports_dir / f"{clean_name}.csv"
        df.to_csv(out_path, index=False)
        exported[out_path.name] = len(df)

    conn = sqlite3.connect(db_path)
    try:
        policy_summary = pd.read_sql_query(POLICY_SUMMARY_SQL, conn)
    finally:
        conn.close()

    summary_path = exports_dir / "policies_summary.csv"
    policy_summary.to_csv(summary_path, index=False)
    exported[summary_path.name] = len(policy_summary)

    return exported


if __name__ == "__main__":
    files = export_tableau_csvs()
    print(f"Exported {len(files)} Tableau-ready CSVs -> {EXPORTS_DIR}")
    for fname, nrows in files.items():
        print(f"  {fname:32s}: {nrows:6,d} rows")
