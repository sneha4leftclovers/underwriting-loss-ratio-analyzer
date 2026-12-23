"""Generate seeded synthetic casualty insurance policies and claims with planted issues.

Planted underwriting patterns:
- 3 loss-making segments:
  1. Construction x West (high claim frequency and severity)
  2. Logistics & Transport x North (high claim frequency)
  3. Manufacturing x East (high severity)
- Broker pricing pressure: Deccan Shield slightly underpriced (higher loss ratio)
- Rising yearly trend across policy years 2021 -> 2024

Planted data quality issues (to be cleaned and logged in Stage 2):
- Duplicate rows in policies and claims
- Null values in key categorical and numeric columns
- Inconsistent labels (whitespace, casing, minor typos/variants)
- Bad dates (end_date < start_date, claim_date < start_date, report_date < claim_date)
- Small number of non-positive premiums and claim amounts
"""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd

SEED = 42
N_POLICIES = 10_000
ROOT_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT_DIR / "data" / "raw"

INDUSTRIES = [
    "Manufacturing",
    "Construction",
    "Logistics & Transport",
    "IT & Services",
    "Retail & Hospitality",
    "Healthcare",
]
INDUSTRY_WEIGHTS = [0.22, 0.16, 0.16, 0.18, 0.16, 0.12]

REGIONS = ["North", "South", "West", "East", "Central", "Northeast"]
REGION_WEIGHTS = [0.24, 0.24, 0.26, 0.12, 0.09, 0.05]

BROKERS = [
    "Apex Broking",
    "Bharat Risk Advisors",
    "Crest Insurance Brokers",
    "Deccan Shield",
    "Echelon Cover",
    "FirstLine Brokers",
    "Ganga Assurance Partners",
    "Horizon Risk India",
]
BROKER_WEIGHTS = [0.16, 0.14, 0.13, 0.13, 0.12, 0.12, 0.10, 0.10]

PRODUCTS = [
    "Commercial General Liability",
    "Workers Compensation",
    "Product Liability",
    "Property & Casualty Package",
]
PRODUCT_WEIGHTS = [0.30, 0.28, 0.20, 0.22]

CAUSES = [
    "Bodily Injury",
    "Property Damage",
    "Equipment Breakdown",
    "Cargo Loss",
    "Third-Party Liability",
    "Workplace Accident",
    "Fire & Allied",
]

# Base premium percentage of sum insured (in INR) by product
PRODUCT_BASE_PCT = {
    "Commercial General Liability": 0.0085,
    "Workers Compensation": 0.0110,
    "Product Liability": 0.0095,
    "Property & Casualty Package": 0.0125,
}

# Expected sum insured (INR) range scale by industry (log-normal medians roughly Rs 20L - Rs 1.2Cr)
INDUSTRY_SI_LOGMEAN = {
    "Manufacturing": 16.0,
    "Construction": 16.1,
    "Logistics & Transport": 15.6,
    "IT & Services": 15.4,
    "Retail & Hospitality": 15.2,
    "Healthcare": 15.7,
}

# Base claim probability per policy-year by industry
INDUSTRY_BASE_FREQ = {
    "Manufacturing": 0.17,
    "Construction": 0.22,
    "Logistics & Transport": 0.21,
    "IT & Services": 0.09,
    "Retail & Hospitality": 0.13,
    "Healthcare": 0.14,
}


def generate_raw_data(seed: int = SEED, n_policies: int = N_POLICIES) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Generate dirty synthetic policies and claims DataFrames and write them to data/raw/."""
    rng = np.random.default_rng(seed)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    # Policy start dates spread across 2021-01-01 to 2024-12-31
    # Weight slightly higher in newer years to mimic portfolio growth
    year_choices = np.array([2021, 2022, 2023, 2024])
    year_probs = np.array([0.22, 0.24, 0.26, 0.28])
    policy_years = rng.choice(year_choices, size=n_policies, p=year_probs)
    day_offsets = rng.integers(0, 365, size=n_policies)
    start_dates = pd.to_datetime([f"{y}-01-01" for y in policy_years]) + pd.to_timedelta(day_offsets, unit="D")
    end_dates = start_dates + pd.Timedelta(days=365)

    industries = rng.choice(INDUSTRIES, size=n_policies, p=INDUSTRY_WEIGHTS)
    regions = rng.choice(REGIONS, size=n_policies, p=REGION_WEIGHTS)
    brokers = rng.choice(BROKERS, size=n_policies, p=BROKER_WEIGHTS)
    products = rng.choice(PRODUCTS, size=n_policies, p=PRODUCT_WEIGHTS)

    sum_insured = np.empty(n_policies, dtype=float)
    premium = np.empty(n_policies, dtype=float)

    for i in range(n_policies):
        si = rng.lognormal(mean=INDUSTRY_SI_LOGMEAN[industries[i]], sigma=0.55)
        si = np.clip(si, 500_000, 50_000_000)  # ₹5 lakh to ₹5 crore
        sum_insured[i] = round(si, -3)  # nearest ₹1,000

        base_pct = PRODUCT_BASE_PCT[products[i]]
        # Mild pricing noise + broker underpricing for Deccan Shield
        broker_factor = 0.84 if brokers[i] == "Deccan Shield" else rng.uniform(0.92, 1.12)
        prem = sum_insured[i] * base_pct * broker_factor * rng.uniform(0.85, 1.18)
        premium[i] = round(max(prem, 5_000.0), 2)

    policy_ids = [f"POL-{i + 1:06d}" for i in range(n_policies)]

    policies = pd.DataFrame({
        "policy_id": policy_ids,
        "start_date": start_dates,
        "end_date": end_dates,
        "industry": industries,
        "region": regions,
        "broker": brokers,
        "product": products,
        "sum_insured": sum_insured,
        "premium": premium,
    })

    # Generate claims (~2,500 target across 10,000 policies, including multi-claim policies)
    year_freq_mult = {2021: 0.80, 2022: 0.95, 2023: 1.12, 2024: 1.32}
    year_sev_mult = {2021: 0.85, 2022: 0.96, 2023: 1.10, 2024: 1.26}

    claim_rows = []
    claim_counter = 1

    for i in range(n_policies):
        ind = industries[i]
        reg = regions[i]
        brk = brokers[i]
        prod = products[i]
        yr = int(policy_years[i])
        prem = premium[i]
        p_start = start_dates[i]

        # Expected number of claims (Poisson rate)
        lam = INDUSTRY_BASE_FREQ[ind] * year_freq_mult[yr] * 1.18
        if prod == "Workers Compensation":
            lam *= 1.15
        elif prod == "Commercial General Liability":
            lam *= 1.05

        # Planted loss-making segments (frequency boost)
        if ind == "Construction" and reg == "West":
            lam *= 2.05
        elif ind == "Logistics & Transport" and reg == "North":
            lam *= 1.95
        elif ind == "Manufacturing" and reg == "East":
            lam *= 1.45

        if brk == "Deccan Shield":
            lam *= 1.22

        n_claims = rng.poisson(lam=lam)
        if n_claims == 0:
            continue

        for _ in range(n_claims):
            # Base severity as a multiple of policy premium (keeps ratios realistic across SI bands)
            sev_factor = rng.lognormal(mean=0.65, sigma=0.72) * year_sev_mult[yr]

            # Planted loss-making segments (severity boost)
            if ind == "Construction" and reg == "West":
                sev_factor *= 1.65
            elif ind == "Logistics & Transport" and reg == "North":
                sev_factor *= 1.35
            elif ind == "Manufacturing" and reg == "East":
                sev_factor *= 1.85

            # Occasional large liability loss
            if rng.random() < 0.03:
                sev_factor *= rng.uniform(2.5, 5.0)

            amount = round(float(np.clip(prem * sev_factor, 2_500.0, sum_insured[i] * 0.85)), 2)

            claim_offset = int(rng.integers(5, 360))
            claim_date = p_start + pd.Timedelta(days=claim_offset)
            report_lag = int(rng.integers(0, 45))
            report_date = claim_date + pd.Timedelta(days=report_lag)

            status = rng.choice(["Paid", "Open", "Rejected"], p=[0.64, 0.26, 0.10])
            cause = rng.choice(CAUSES)

            claim_rows.append({
                "claim_id": f"CLM-{claim_counter:06d}",
                "policy_id": policy_ids[i],
                "claim_date": claim_date,
                "report_date": report_date,
                "amount": amount,
                "status": status,
                "cause": cause,
            })
            claim_counter += 1

    claims = pd.DataFrame(claim_rows)

    # Inject planted data quality issues
    policies_dirty, claims_dirty = _inject_data_issues(policies, claims, rng)

    policies_dirty.to_csv(RAW_DIR / "policies_raw.csv", index=False)
    claims_dirty.to_csv(RAW_DIR / "claims_raw.csv", index=False)
    return policies_dirty, claims_dirty


def _inject_data_issues(
    policies: pd.DataFrame,
    claims: pd.DataFrame,
    rng: np.random.Generator,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Inject duplicates, nulls, inconsistent labels, bad dates, and invalid amounts."""
    pol = policies.copy()
    clm = claims.copy()

    # 1. Inconsistent labels (casing, whitespace, minor typos)
    pol_region_mess = {
        "North": ["north", " NORTH ", "Noth"],
        "West": ["west", "WEST ", " West"],
        "South": ["south", "SOUTH"],
        "East": ["east", " EAST"],
    }
    for clean_val, variants in pol_region_mess.items():
        idx = pol.index[pol["region"] == clean_val]
        pick = rng.choice(idx, size=min(45, len(idx) // 10), replace=False)
        pol.loc[pick, "region"] = rng.choice(variants, size=len(pick))

    pol_ind_mess = {
        "Construction": ["construction", "Constructn", "Construction "],
        "Manufacturing": ["manufacturing", "MANUFAC.", " Manufacturing"],
        "Logistics & Transport": ["logistics & transport", "Logistics and Transport"],
        "IT & Services": ["it & services", "IT and Services"],
    }
    for clean_val, variants in pol_ind_mess.items():
        idx = pol.index[pol["industry"] == clean_val]
        pick = rng.choice(idx, size=min(40, len(idx) // 10), replace=False)
        pol.loc[pick, "industry"] = rng.choice(variants, size=len(pick))

    status_mess = {
        "Paid": ["paid", "PAID "],
        "Open": ["open", " Open"],
        "Rejected": ["rejected", "REJECTED", "Reject"],
    }
    for clean_val, variants in status_mess.items():
        idx = clm.index[clm["status"] == clean_val]
        pick = rng.choice(idx, size=min(30, len(idx) // 10), replace=False)
        clm.loc[pick, "status"] = rng.choice(variants, size=len(pick))

    # 2. Nulls
    pol.loc[rng.choice(pol.index, size=35, replace=False), "region"] = np.nan
    pol.loc[rng.choice(pol.index, size=25, replace=False), "broker"] = np.nan
    pol.loc[rng.choice(pol.index, size=20, replace=False), "sum_insured"] = np.nan
    pol.loc[rng.choice(pol.index, size=18, replace=False), "premium"] = np.nan

    clm.loc[rng.choice(clm.index, size=28, replace=False), "cause"] = np.nan
    clm.loc[rng.choice(clm.index, size=22, replace=False), "report_date"] = pd.NaT
    clm.loc[rng.choice(clm.index, size=15, replace=False), "amount"] = np.nan

    # 3. Bad dates
    bad_pol_dates = rng.choice(pol.index, size=40, replace=False)
    pol.loc[bad_pol_dates, "end_date"] = pol.loc[bad_pol_dates, "start_date"] - pd.to_timedelta(
        rng.integers(5, 60, size=len(bad_pol_dates)), unit="D"
    )

    pol_start_map = pol.set_index("policy_id")["start_date"]
    bad_claim_dates = rng.choice(clm.index, size=35, replace=False)
    clm.loc[bad_claim_dates, "claim_date"] = (
        clm.loc[bad_claim_dates, "policy_id"].map(pol_start_map)
        - pd.to_timedelta(rng.integers(5, 45, size=len(bad_claim_dates)), unit="D")
    )

    bad_report_idx = clm.index[clm["report_date"].notna()]
    bad_report_dates = rng.choice(bad_report_idx, size=40, replace=False)
    clm.loc[bad_report_dates, "report_date"] = clm.loc[bad_report_dates, "claim_date"] - pd.to_timedelta(
        rng.integers(1, 20, size=len(bad_report_dates)), unit="D"
    )

    # 4. Small number of non-positive premiums and claim amounts
    bad_prem_idx = pol.index[pol["premium"].notna()]
    pol.loc[rng.choice(bad_prem_idx, size=10, replace=False), "premium"] = 0.0

    bad_amt_idx = clm.index[clm["amount"].notna()]
    clm.loc[rng.choice(bad_amt_idx, size=12, replace=False), "amount"] = -15_000.0

    # Format dates as ISO strings before saving
    for col in ("start_date", "end_date"):
        pol[col] = pd.to_datetime(pol[col]).dt.strftime("%Y-%m-%d")
    for col in ("claim_date", "report_date"):
        clm[col] = pd.to_datetime(clm[col]).dt.strftime("%Y-%m-%d")

    # 5. Duplicates (injected last so they are exact/near duplicates of raw records)
    pol_dups = pol.sample(n=120, random_state=int(rng.integers(0, 10_000)))
    pol = pd.concat([pol, pol_dups], ignore_index=True)

    clm_dups = clm.sample(n=45, random_state=int(rng.integers(0, 10_000)))
    clm = pd.concat([clm, clm_dups], ignore_index=True)

    return pol, clm


if __name__ == "__main__":
    pol_df, clm_df = generate_raw_data()
    print(f"Generated raw policies: {len(pol_df):,} rows -> {RAW_DIR / 'policies_raw.csv'}")
    print(f"Generated raw claims:   {len(clm_df):,} rows -> {RAW_DIR / 'claims_raw.csv'}")
    print("\nQuick dirty-data checks:")
    print(f"  Duplicate policy_ids:   {pol_df['policy_id'].duplicated().sum()}")
    print(f"  Duplicate claim_ids:    {clm_df['claim_id'].duplicated().sum()}")
    print(f"  Policy nulls (total):   {int(pol_df.isna().sum().sum())}")
    print(f"  Claim nulls (total):    {int(clm_df.isna().sum().sum())}")
    print(f"  Unique raw regions:     {pol_df['region'].nunique(dropna=True)}")
    print(f"  Unique raw industries:  {pol_df['industry'].nunique(dropna=True)}")
    print(f"  Unique raw statuses:    {clm_df['status'].nunique(dropna=True)}")
