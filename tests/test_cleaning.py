"""Unit tests for data cleaning rules (labels, zero premium, bad dates, orphans, status)."""

from __future__ import annotations

import pandas as pd
from src.clean_data import (
    CANONICAL_INDUSTRIES,
    CANONICAL_REGIONS,
    CANONICAL_STATUSES,
    clean_claims,
    clean_policies,
)


def _sample_policies() -> pd.DataFrame:
    return pd.DataFrame([
        # Valid row with messy labels
        {
            "policy_id": "POL-1",
            "start_date": "2023-01-01",
            "end_date": "2024-01-01",
            "industry": "  Constructn ",
            "region": " noth ",
            "broker": "Apex Broking",
            "product": "Workers Compensation",
            "sum_insured": 1_000_000,
            "premium": 10_000,
        },
        # Duplicate of POL-1 (should be dropped)
        {
            "policy_id": "POL-1",
            "start_date": "2023-01-01",
            "end_date": "2024-01-01",
            "industry": "Construction",
            "region": "North",
            "broker": "Apex Broking",
            "product": "Workers Compensation",
            "sum_insured": 1_000_000,
            "premium": 10_000,
        },
        # Zero premium (must be dropped)
        {
            "policy_id": "POL-ZERO",
            "start_date": "2023-01-01",
            "end_date": "2024-01-01",
            "industry": "MANUFAC.",
            "region": "WEST ",
            "broker": "Deccan Shield",
            "product": "Product Liability",
            "sum_insured": 2_000_000,
            "premium": 0.0,
        },
        # Unrecognized region (must be dropped)
        {
            "policy_id": "POL-BADREG",
            "start_date": "2023-01-01",
            "end_date": "2024-01-01",
            "industry": "Healthcare",
            "region": "Atlantis",
            "broker": "Apex Broking",
            "product": "Product Liability",
            "sum_insured": 2_000_000,
            "premium": 20_000,
        },
        # Bad dates: end_date before start_date (must be dropped)
        {
            "policy_id": "POL-BADDATE",
            "start_date": "2023-06-01",
            "end_date": "2023-05-01",
            "industry": "IT & Services",
            "region": "south",
            "broker": "Echelon Cover",
            "product": "Commercial General Liability",
            "sum_insured": 1_500_000,
            "premium": 12_000,
        },
    ])


def test_label_cleaning_and_zero_premium_drop():
    log = []
    pol = clean_policies(_sample_policies(), log)

    assert len(pol) == 1
    assert pol.loc[0, "policy_id"] == "POL-1"
    assert pol.loc[0, "region"] == "North"
    assert pol.loc[0, "industry"] == "Construction"
    assert set(pol["region"]).issubset(CANONICAL_REGIONS)
    assert set(pol["industry"]).issubset(CANONICAL_INDUSTRIES)

    log_map = {e["step"]: e["rows_affected"] for e in log}
    assert log_map["deduplicate"] == 1
    assert log_map["drop_invalid_premium"] == 1
    assert log_map["drop_missing_or_invalid_region_industry"] == 1
    assert log_map["drop_bad_policy_dates"] == 1


def test_claim_status_amounts_orphans_and_dates():
    pol_log = []
    pol = clean_policies(_sample_policies(), pol_log)

    raw_claims = pd.DataFrame([
        # Paid claim (incurred = 1) with messy casing
        {
            "claim_id": "CLM-1",
            "policy_id": "POL-1",
            "claim_date": "2023-03-01",
            "report_date": "2023-03-10",
            "amount": 5_000,
            "status": "  PAID ",
            "cause": "Bodily Injury",
        },
        # Open claim (incurred = 1), missing cause flagged as Unknown
        {
            "claim_id": "CLM-2",
            "policy_id": "POL-1",
            "claim_date": "2023-04-01",
            "report_date": None,
            "amount": 3_000,
            "status": "open",
            "cause": None,
        },
        # Rejected claim (incurred = 0, incurred_amount = 0.0)
        {
            "claim_id": "CLM-3",
            "policy_id": "POL-1",
            "claim_date": "2023-05-01",
            "report_date": "2023-05-02",
            "amount": 99_000,
            "status": "Reject",
            "cause": "Property Damage",
        },
        # Orphan claim (matches dropped POL-ZERO -> must be dropped)
        {
            "claim_id": "CLM-ORPHAN",
            "policy_id": "POL-ZERO",
            "claim_date": "2023-05-01",
            "report_date": "2023-05-05",
            "amount": 4_000,
            "status": "Paid",
            "cause": "Cargo Loss",
        },
        # Null amount (must be dropped, never invented)
        {
            "claim_id": "CLM-NULLAMT",
            "policy_id": "POL-1",
            "claim_date": "2023-05-01",
            "report_date": "2023-05-05",
            "amount": None,
            "status": "Paid",
            "cause": "Cargo Loss",
        },
        # Report date before claim date (must be dropped)
        {
            "claim_id": "CLM-BADREP",
            "policy_id": "POL-1",
            "claim_date": "2023-05-10",
            "report_date": "2023-05-05",
            "amount": 2_000,
            "status": "Paid",
            "cause": "Fire & Allied",
        },
    ])

    clm_log = []
    clm = clean_claims(raw_claims, pol, clm_log)

    assert len(clm) == 3
    assert set(clm["status"]).issubset(CANONICAL_STATUSES)

    by_id = clm.set_index("claim_id")
    assert by_id.loc["CLM-1", "status"] == "Paid"
    assert by_id.loc["CLM-1", "is_incurred"] == 1
    assert by_id.loc["CLM-1", "incurred_amount"] == 5_000.0

    assert by_id.loc["CLM-2", "status"] == "Open"
    assert by_id.loc["CLM-2", "is_incurred"] == 1
    assert by_id.loc["CLM-2", "cause"] == "Unknown"

    assert by_id.loc["CLM-3", "status"] == "Rejected"
    assert by_id.loc["CLM-3", "is_incurred"] == 0
    assert by_id.loc["CLM-3", "incurred_amount"] == 0.0

    log_map = {e["step"]: e["rows_affected"] for e in clm_log}
    assert log_map["drop_invalid_amount"] == 1
    assert log_map["drop_orphan_claims"] == 1
    assert log_map["drop_bad_report_dates"] == 1
    assert log_map["flag_missing_cause"] == 1
    assert log_map["flag_missing_report_date"] == 1
