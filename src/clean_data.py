"""Clean raw policies and claims data, logging every fix with exact row counts.

Cleaning policy:
- Standardize labels to the 6 canonical regions, 6 industries, and 3 claim statuses.
- Do NOT invent (impute) claim amounts, premiums, or sum insured.
- Drop unfixable rows (bad dates, missing critical values, non-positive amounts/premiums)
  and log the exact reason and row counts.
- Report and drop orphan claims that have no matching policy after policy cleaning.
- Claim status treatment for Loss Ratio:
    * Paid     -> included in incurred claims (is_incurred = 1)
    * Open     -> included in incurred claims (is_incurred = 1)
    * Rejected -> excluded from incurred claims (is_incurred = 0)
"""

from __future__ import annotations

import json
from pathlib import Path
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT_DIR / "data" / "raw"
CLEAN_DIR = ROOT_DIR / "data" / "clean"

CANONICAL_REGIONS = {"North", "South", "West", "East", "Central", "Northeast"}
CANONICAL_INDUSTRIES = {
    "Manufacturing",
    "Construction",
    "Logistics & Transport",
    "IT & Services",
    "Retail & Hospitality",
    "Healthcare",
}
CANONICAL_STATUSES = {"Paid", "Open", "Rejected"}

REGION_MAP = {
    "north": "North",
    "noth": "North",
    "south": "South",
    "west": "West",
    "east": "East",
    "central": "Central",
    "northeast": "Northeast",
}

INDUSTRY_MAP = {
    "manufacturing": "Manufacturing",
    "manufac.": "Manufacturing",
    "construction": "Construction",
    "constructn": "Construction",
    "logistics & transport": "Logistics & Transport",
    "logistics and transport": "Logistics & Transport",
    "it & services": "IT & Services",
    "it and services": "IT & Services",
    "retail & hospitality": "Retail & Hospitality",
    "healthcare": "Healthcare",
}

STATUS_MAP = {
    "paid": "Paid",
    "open": "Open",
    "rejected": "Rejected",
    "reject": "Rejected",
}


def _log_step(
    log: list[dict],
    dataset: str,
    step: str,
    action: str,
    rows_before: int,
    rows_after: int,
    rows_affected: int,
    reason: str,
) -> None:
    log.append({
        "dataset": dataset,
        "step": step,
        "action": action,
        "rows_before": int(rows_before),
        "rows_after": int(rows_after),
        "rows_affected": int(rows_affected),
        "reason": reason,
    })


def standardize_label(series: pd.Series, mapping: dict[str, str]) -> pd.Series:
    """Trim whitespace, lowercase for lookup, and map to canonical labels."""
    def _clean(val):
        if pd.isna(val):
            return pd.NA
        key = str(val).strip().lower()
        return mapping.get(key, str(val).strip())

    return series.map(_clean)


def clean_policies(raw_policies: pd.DataFrame, log: list[dict]) -> pd.DataFrame:
    """Clean policies DataFrame and append each step to `log`."""
    df = raw_policies.copy()

    # 1. Remove duplicate policy_ids
    before = len(df)
    df = df.drop_duplicates(subset=["policy_id"], keep="first").copy()
    _log_step(
        log, "policies", "deduplicate", "drop",
        before, len(df), before - len(df),
        "Duplicate policy_id records kept first occurrence only",
    )

    # 2. Standardize region and industry labels
    raw_regions = df["region"].copy()
    df["region"] = standardize_label(df["region"], REGION_MAP)
    changed_reg = int((raw_regions.fillna("__NA__").astype(str) != df["region"].fillna("__NA__").astype(str)).sum())
    _log_step(
        log, "policies", "standardize_region", "transform",
        len(df), len(df), changed_reg,
        "Trimmed whitespace, fixed casing and typos (e.g. 'Noth' -> 'North') to 6 canonical regions",
    )

    raw_ind = df["industry"].copy()
    df["industry"] = standardize_label(df["industry"], INDUSTRY_MAP)
    changed_ind = int((raw_ind.fillna("__NA__").astype(str) != df["industry"].fillna("__NA__").astype(str)).sum())
    _log_step(
        log, "policies", "standardize_industry", "transform",
        len(df), len(df), changed_ind,
        "Trimmed whitespace, fixed casing and variants (e.g. 'Constructn', 'MANUFAC.') to 6 canonical industries",
    )

    # 3. Validate labels are in canonical sets
    before = len(df)
    valid_labels = df["region"].isin(CANONICAL_REGIONS) & df["industry"].isin(CANONICAL_INDUSTRIES)
    df = df[valid_labels].copy()
    _log_step(
        log, "policies", "drop_missing_or_invalid_region_industry", "drop",
        before, len(df), before - len(df),
        "Dropped policies with null or unrecognized region/industry (not in canonical 6x6 sets)",
    )

    # 4. Drop missing broker (do not guess broker attribution)
    before = len(df)
    df = df[df["broker"].notna() & (df["broker"].astype(str).str.strip() != "")].copy()
    df["broker"] = df["broker"].astype(str).str.strip()
    df["product"] = df["product"].astype(str).str.strip()
    _log_step(
        log, "policies", "drop_null_broker", "drop",
        before, len(df), before - len(df),
        "Dropped policies with missing broker to avoid misattributing broker performance",
    )

    # 5. Parse dates and drop invalid date ranges (end_date <= start_date or unparseable)
    df["start_date"] = pd.to_datetime(df["start_date"], errors="coerce")
    df["end_date"] = pd.to_datetime(df["end_date"], errors="coerce")
    before = len(df)
    valid_dates = (
        df["start_date"].notna()
        & df["end_date"].notna()
        & (df["end_date"] > df["start_date"])
    )
    df = df[valid_dates].copy()
    _log_step(
        log, "policies", "drop_bad_policy_dates", "drop",
        before, len(df), before - len(df),
        "Dropped policies with missing dates or end_date <= start_date (unfixable term)",
    )

    # 6. Numeric validation: do not invent premium or sum_insured
    df["sum_insured"] = pd.to_numeric(df["sum_insured"], errors="coerce")
    df["premium"] = pd.to_numeric(df["premium"], errors="coerce")

    before = len(df)
    valid_si = df["sum_insured"].notna() & (df["sum_insured"] > 0)
    df = df[valid_si].copy()
    _log_step(
        log, "policies", "drop_invalid_sum_insured", "drop",
        before, len(df), before - len(df),
        "Dropped policies with null or non-positive sum_insured (never invented)",
    )

    before = len(df)
    valid_prem = df["premium"].notna() & (df["premium"] > 0)
    df = df[valid_prem].copy()
    _log_step(
        log, "policies", "drop_invalid_premium", "drop",
        before, len(df), before - len(df),
        "Dropped policies with null or non-positive premium (cannot compute loss ratio)",
    )

    # Derived policy fields (known at policy start)
    df["policy_year"] = df["start_date"].dt.year.astype(int)
    df["policy_days"] = (df["end_date"] - df["start_date"]).dt.days.astype(int)
    # Historical 1-year cohorts are treated as fully earned for their policy year
    df["earned_premium"] = df["premium"].round(2)

    df["start_date"] = df["start_date"].dt.strftime("%Y-%m-%d")
    df["end_date"] = df["end_date"].dt.strftime("%Y-%m-%d")
    return df.reset_index(drop=True)


def clean_claims(raw_claims: pd.DataFrame, clean_policies_df: pd.DataFrame, log: list[dict]) -> pd.DataFrame:
    """Clean claims DataFrame against cleaned policies and append each step to `log`."""
    df = raw_claims.copy()

    # 1. Remove duplicate claim_ids
    before = len(df)
    df = df.drop_duplicates(subset=["claim_id"], keep="first").copy()
    _log_step(
        log, "claims", "deduplicate", "drop",
        before, len(df), before - len(df),
        "Duplicate claim_id records kept first occurrence only",
    )

    # 2. Standardize status labels to the 3 canonical statuses
    raw_status = df["status"].copy()
    df["status"] = standardize_label(df["status"], STATUS_MAP)
    changed_status = int((raw_status.fillna("__NA__").astype(str) != df["status"].fillna("__NA__").astype(str)).sum())
    _log_step(
        log, "claims", "standardize_status", "transform",
        len(df), len(df), changed_status,
        "Trimmed whitespace, fixed casing and variants (e.g. 'Reject' -> 'Rejected') to 3 canonical statuses",
    )

    before = len(df)
    df = df[df["status"].isin(CANONICAL_STATUSES)].copy()
    _log_step(
        log, "claims", "drop_invalid_status", "drop",
        before, len(df), before - len(df),
        "Dropped claims with null or unrecognized status (not Paid/Open/Rejected)",
    )

    # 3. Do NOT invent claim amounts: drop null or non-positive amounts
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
    before = len(df)
    valid_amt = df["amount"].notna() & (df["amount"] > 0)
    df = df[valid_amt].copy()
    _log_step(
        log, "claims", "drop_invalid_amount", "drop",
        before, len(df), before - len(df),
        "Dropped claims with null or non-positive amount (claim amounts are never invented)",
    )

    # 4. Flag missing cause as 'Unknown' (categorical metadata, does not affect financials)
    missing_cause = int(df["cause"].isna().sum() + (df["cause"].astype(str).str.strip() == "").sum())
    df["cause"] = df["cause"].fillna("Unknown").astype(str).str.strip()
    df.loc[df["cause"] == "", "cause"] = "Unknown"
    _log_step(
        log, "claims", "flag_missing_cause", "flag",
        len(df), len(df), missing_cause,
        "Replaced missing cause with 'Unknown' to preserve valid claim amounts",
    )

    # 5. Drop orphan claims with no matching clean policy
    pol_dates = clean_policies_df[["policy_id", "start_date", "end_date"]].copy()
    pol_dates["p_start"] = pd.to_datetime(pol_dates["start_date"])
    pol_dates["p_end"] = pd.to_datetime(pol_dates["end_date"])

    df = df.merge(pol_dates[["policy_id", "p_start", "p_end"]], on="policy_id", how="left")
    before = len(df)
    orphan_mask = df["p_start"].isna()
    orphan_count = int(orphan_mask.sum())
    df = df[~orphan_mask].copy()
    _log_step(
        log, "claims", "drop_orphan_claims", "drop",
        before, len(df), orphan_count,
        "Dropped claims with no matching cleaned policy_id (orphan claims)",
    )

    # 6. Validate dates: claim_date must fall within [p_start, p_end], report_date >= claim_date (if present)
    df["claim_date"] = pd.to_datetime(df["claim_date"], errors="coerce")
    df["report_date"] = pd.to_datetime(df["report_date"], errors="coerce")

    before = len(df)
    valid_claim_date = (
        df["claim_date"].notna()
        & (df["claim_date"] >= df["p_start"])
        & (df["claim_date"] <= df["p_end"])
    )
    df = df[valid_claim_date].copy()
    _log_step(
        log, "claims", "drop_bad_claim_dates", "drop",
        before, len(df), before - len(df),
        "Dropped claims with missing claim_date or claim_date outside policy coverage window",
    )

    before = len(df)
    valid_report_date = df["report_date"].isna() | (df["report_date"] >= df["claim_date"])
    bad_report_count = int((~valid_report_date).sum())
    df = df[valid_report_date].copy()
    _log_step(
        log, "claims", "drop_bad_report_dates", "drop",
        before, len(df), bad_report_count,
        "Dropped claims where report_date precedes claim_date (impossible reporting timeline)",
    )

    missing_report = int(df["report_date"].isna().sum())
    _log_step(
        log, "claims", "flag_missing_report_date", "flag",
        len(df), len(df), missing_report,
        "Kept claims with null report_date (does not invalidate incurred amount or claim_date)",
    )

    # Flag incurred claims (Paid + Open included; Rejected excluded)
    df["is_incurred"] = df["status"].isin(["Paid", "Open"]).astype(int)
    df["incurred_amount"] = df["amount"].where(df["is_incurred"] == 1, 0.0).round(2)

    df["claim_date"] = df["claim_date"].dt.strftime("%Y-%m-%d")
    df["report_date"] = df["report_date"].dt.strftime("%Y-%m-%d")
    df = df.drop(columns=["p_start", "p_end"])
    return df.reset_index(drop=True)


def run_cleaning() -> tuple[pd.DataFrame, pd.DataFrame, list[dict]]:
    """Run full cleaning pipeline from data/raw/ to data/clean/."""
    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    raw_policies = pd.read_csv(RAW_DIR / "policies_raw.csv")
    raw_claims = pd.read_csv(RAW_DIR / "claims_raw.csv")

    log: list[dict] = []
    policies_clean = clean_policies(raw_policies, log)
    claims_clean = clean_claims(raw_claims, policies_clean, log)

    policies_clean.to_csv(CLEAN_DIR / "policies_clean.csv", index=False)
    claims_clean.to_csv(CLEAN_DIR / "claims_clean.csv", index=False)

    with open(CLEAN_DIR / "cleaning_log.json", "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2)
    pd.DataFrame(log).to_csv(CLEAN_DIR / "cleaning_log.csv", index=False)

    return policies_clean, claims_clean, log


if __name__ == "__main__":
    pol_clean, clm_clean, log = run_cleaning()
    print(f"Cleaned policies: {len(pol_clean):,} rows -> {CLEAN_DIR / 'policies_clean.csv'}")
    print(f"Cleaned claims:   {len(clm_clean):,} rows -> {CLEAN_DIR / 'claims_clean.csv'}")
    print("\nCanonical label counts:")
    print(f"  Regions ({pol_clean['region'].nunique()}):    {sorted(pol_clean['region'].unique())}")
    print(f"  Industries ({pol_clean['industry'].nunique()}): {sorted(pol_clean['industry'].unique())}")
    print(f"  Statuses ({clm_clean['status'].nunique()}):   {clm_clean['status'].value_counts().to_dict()}")
    print("\nCleaning Log:")
    for entry in log:
        print(
            f"  [{entry['dataset']:8s}] {entry['step']:40s} | {entry['action']:9s} | "
            f"{entry['rows_before']:5d} -> {entry['rows_after']:5d} (affected: {entry['rows_affected']:3d})"
        )
