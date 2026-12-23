-- 01_loss_ratio_by_industry.sql
-- Purpose: Loss ratio by industry (incurred claims / earned premium).
-- Important: Aggregate claims per policy FIRST (only is_incurred = 1: Paid + Open; Rejected excluded)
-- before joining to fact_policies so earned_premium is never double-counted.

WITH policy_claims AS (
    SELECT
        policy_id,
        COUNT(claim_id) AS incurred_claim_count,
        SUM(incurred_amount) AS incurred_claims_inr
    FROM fact_claims
    WHERE is_incurred = 1
    GROUP BY policy_id
),
industry_totals AS (
    SELECT
        di.industry_name AS industry,
        COUNT(fp.policy_id) AS policy_count,
        SUM(fp.earned_premium) AS earned_premium_inr,
        SUM(COALESCE(pc.incurred_claim_count, 0)) AS incurred_claims_count,
        SUM(COALESCE(pc.incurred_claims_inr, 0.0)) AS incurred_claims_inr
    FROM fact_policies fp
    JOIN dim_industry di ON fp.industry_id = di.industry_id
    LEFT JOIN policy_claims pc ON fp.policy_id = pc.policy_id
    GROUP BY di.industry_name
)
SELECT
    industry,
    policy_count,
    ROUND(earned_premium_inr, 2) AS earned_premium_inr,
    incurred_claims_count,
    ROUND(incurred_claims_inr, 2) AS incurred_claims_inr,
    ROUND(100.0 * incurred_claims_inr / earned_premium_inr, 2) AS loss_ratio_pct,
    ROUND(100.0 * incurred_claims_inr / SUM(incurred_claims_inr) OVER (), 2) AS share_of_claims_pct,
    RANK() OVER (ORDER BY (incurred_claims_inr / earned_premium_inr) DESC) AS loss_ratio_rank
FROM industry_totals
ORDER BY loss_ratio_pct DESC;
