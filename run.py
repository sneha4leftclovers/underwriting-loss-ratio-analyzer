"""End-to-end pipeline orchestrator for Underwriting Loss Ratio Analyzer.

Runs all 6 data & modeling stages in sequence:
  1. Generate seeded synthetic raw data (data/raw/)
  2. Clean data with full audit log (data/clean/)
  3. Load SQLite star schema (data/underwriting.db)
  4. Execute 8 SQL queries & verify exact reconciliation against clean CSVs
  5. Train claim risk prediction models (2021-2023 train, 2024 test) + calibration (models/)
  6. Export tidy CSVs for Tableau Public (exports/)

Usage:
    python run.py
"""

from __future__ import annotations

import sys

from src.generate_data import generate_raw_data
from src.clean_data import run_cleaning
from src.load_db import load_star_schema
from src.run_queries import verify_sql_matches_clean_csv
from src.train_model import train_and_evaluate
from src.export_csv import export_tableau_csvs


def main() -> int:
    print("==========================================")
    print("Underwriting Loss Ratio Analyzer Pipeline")
    print("==========================================\n")

    # 1. Generate raw synthetic data
    print("[1/6] Generating seeded synthetic data...")
    pol_raw, clm_raw = generate_raw_data()
    print(f"      Raw policies: {len(pol_raw):,} | Raw claims: {len(clm_raw):,}")

    # 2. Clean data with logging
    print("[2/6] Cleaning data and logging every fix...")
    pol_clean, clm_clean, log = run_cleaning()
    print(f"      Clean policies: {len(pol_clean):,} | Clean claims: {len(clm_clean):,} ({len(log)} log entries)")

    # 3. Load SQLite star schema
    print("[3/6] Loading SQLite star schema...")
    counts = load_star_schema()
    print(f"      Loaded {len(counts)} tables (fact_policies={counts['fact_policies']:,}, fact_claims={counts['fact_claims']:,})")

    # 4. Run 8 SQL queries & reconcile totals
    print("[4/6] Running SQL queries and reconciling totals...")
    rec = verify_sql_matches_clean_csv()
    all_match = all(v["match"] for v in rec["checks"].values())
    exp = rec["expected_csv"]
    print(
        f"      Portfolio LR: {exp['loss_ratio_pct']:.2f}% "
        f"(₹{exp['incurred_claims_inr']:,.2f} / ₹{exp['earned_premium_inr']:,.2f}) | "
        f"SQL reconciliation: {'ALL MATCH' if all_match else 'MISMATCH FOUND'}"
    )
    if not all_match:
        print("ERROR: SQL reconciliation failed!")
        return 1

    # 5. Train claim risk prediction models
    print("[5/6] Training claim risk models (2021-2023 -> 2024)...")
    metrics = train_and_evaluate()
    w = metrics["winner"]
    cm = w["calibrated_metrics"]
    print(
        f"      Winner: {w['name']} | Calibrated ROC-AUC={cm['roc_auc']:.4f}, "
        f"PR-AUC={cm['pr_auc']:.4f}, Brier={cm['brier_score']:.4f}"
    )

    # 6. Export tidy CSVs for Tableau Public
    print("[6/6] Exporting tidy CSVs for Tableau Public...")
    exported = export_tableau_csvs()
    print(f"      Exported {len(exported)} files to exports/")

    print("\nPipeline completed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
