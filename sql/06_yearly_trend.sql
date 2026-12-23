-- 06_yearly_trend.sql
-- Purpose: Yearly underwriting performance grouped by policy_year.
-- Aggregates incurred claims (is_incurred = 1) per policy before joining to fact_policies
-- so earned_premium is never double-counted. Uses LAG() window function for YoY change.

WITH policy_claims AS (
    SELECT
        policy_id,
        COUNT(claim_id) AS incurred_claim_count,
        SUM(incurred_amount) AS incurred_claims_inr
    FROM fact_claims
    WHERE is_incurred = 1
    GROUP BY policy_id
),
yearly_totals AS (
    SELECT
        fp.policy_year,
        COUNT(fp.policy_id) AS policy_count,
        SUM(fp.earned_premium) AS earned_premium_inr,
        SUM(COALESCE(pc.incurred_claim_count, 0)) AS incurred_claims_count,
        SUM(COALESCE(pc.incurred_claims_inr, 0.0)) AS incurred_claims_inr
    FROM fact_policies fp
    LEFT JOIN policy_claims pc ON fp.policy_id = pc.policy_id
    GROUP BY fp.policy_year
)
SELECT
    policy_year,
    policy_count,
    ROUND(earned_premium_inr, 2) AS earned_premium_inr,
    incurred_claims_count,
    ROUND(incurred_claims_inr, 2) AS incurred_claims_inr,
    ROUND(100.0 * incurred_claims_count / policy_count, 2) AS claims_per_100_policies,
    ROUND(
        CASE WHEN incurred_claims_count > 0
             THEN incurred_claims_inr / incurred_claims_count
             ELSE 0.0 END,
        2
    ) AS avg_severity_inr,
    ROUND(100.0 * incurred_claims_inr / earned_premium_inr, 2) AS loss_ratio_pct,
    ROUND(
        (100.0 * incurred_claims_inr / earned_premium_inr)
        - LAG(100.0 * incurred_claims_inr / earned_premium_inr) OVER (ORDER BY policy_year),
        2
    ) AS yoy_loss_ratio_change_pts
FROM yearly_totals
ORDER BY policy_year;
