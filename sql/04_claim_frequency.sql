-- 04_claim_frequency.sql
-- Purpose: Incurred claim frequency (claims per 100 policies) by industry and region.
-- Counts only is_incurred = 1 (Paid + Open; Rejected excluded) and aggregates per policy first.

WITH policy_claims AS (
    SELECT
        policy_id,
        COUNT(claim_id) AS incurred_claim_count,
        MAX(1) AS had_incurred_claim
    FROM fact_claims
    WHERE is_incurred = 1
    GROUP BY policy_id
),
segment_freq AS (
    SELECT
        di.industry_name AS industry,
        dr.region_name AS region,
        COUNT(fp.policy_id) AS policy_count,
        SUM(COALESCE(pc.had_incurred_claim, 0)) AS policies_with_claim,
        SUM(COALESCE(pc.incurred_claim_count, 0)) AS incurred_claims_count
    FROM fact_policies fp
    JOIN dim_industry di ON fp.industry_id = di.industry_id
    JOIN dim_region dr ON fp.region_id = dr.region_id
    LEFT JOIN policy_claims pc ON fp.policy_id = pc.policy_id
    GROUP BY di.industry_name, dr.region_name
)
SELECT
    industry,
    region,
    policy_count,
    policies_with_claim,
    incurred_claims_count,
    ROUND(100.0 * incurred_claims_count / policy_count, 2) AS claims_per_100_policies,
    ROUND(100.0 * policies_with_claim / policy_count, 2) AS pct_policies_with_claim,
    RANK() OVER (ORDER BY (1.0 * incurred_claims_count / policy_count) DESC) AS frequency_rank
FROM segment_freq
ORDER BY claims_per_100_policies DESC;
