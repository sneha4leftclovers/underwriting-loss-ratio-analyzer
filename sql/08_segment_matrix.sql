-- 08_segment_matrix.sql
-- Purpose: Industry x Region underwriting matrix (loss ratio, frequency, severity).
-- Aggregates incurred claims (is_incurred = 1) per policy before joining to fact_policies
-- so earned_premium is never double-counted.

WITH policy_claims AS (
    SELECT
        policy_id,
        COUNT(claim_id) AS incurred_claim_count,
        SUM(incurred_amount) AS incurred_claims_inr
    FROM fact_claims
    WHERE is_incurred = 1
    GROUP BY policy_id
),
segment_totals AS (
    SELECT
        di.industry_name AS industry,
        dr.region_name AS region,
        COUNT(fp.policy_id) AS policy_count,
        SUM(fp.earned_premium) AS earned_premium_inr,
        SUM(COALESCE(pc.incurred_claim_count, 0)) AS incurred_claims_count,
        SUM(COALESCE(pc.incurred_claims_inr, 0.0)) AS incurred_claims_inr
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
    ROUND(earned_premium_inr, 2) AS earned_premium_inr,
    incurred_claims_count,
    ROUND(incurred_claims_inr, 2) AS incurred_claims_inr,
    ROUND(earned_premium_inr - incurred_claims_inr, 2) AS underwriting_margin_inr,
    ROUND(100.0 * incurred_claims_count / policy_count, 2) AS claims_per_100_policies,
    ROUND(
        CASE WHEN incurred_claims_count > 0
             THEN incurred_claims_inr / incurred_claims_count
             ELSE 0.0 END,
        2
    ) AS avg_severity_inr,
    ROUND(100.0 * incurred_claims_inr / earned_premium_inr, 2) AS loss_ratio_pct,
    DENSE_RANK() OVER (ORDER BY (incurred_claims_inr / earned_premium_inr) DESC) AS segment_risk_rank
FROM segment_totals
ORDER BY loss_ratio_pct DESC;
