-- 03_loss_ratio_by_broker.sql
-- Purpose: Loss ratio and underwriting margin by broker.
-- Aggregates incurred claims (is_incurred = 1) per policy before joining to fact_policies
-- to prevent earned_premium double-counting.

WITH policy_claims AS (
    SELECT
        policy_id,
        COUNT(claim_id) AS incurred_claim_count,
        SUM(incurred_amount) AS incurred_claims_inr
    FROM fact_claims
    WHERE is_incurred = 1
    GROUP BY policy_id
),
broker_totals AS (
    SELECT
        db.broker_name AS broker,
        COUNT(fp.policy_id) AS policy_count,
        SUM(fp.earned_premium) AS earned_premium_inr,
        SUM(COALESCE(pc.incurred_claim_count, 0)) AS incurred_claims_count,
        SUM(COALESCE(pc.incurred_claims_inr, 0.0)) AS incurred_claims_inr
    FROM fact_policies fp
    JOIN dim_broker db ON fp.broker_id = db.broker_id
    LEFT JOIN policy_claims pc ON fp.policy_id = pc.policy_id
    GROUP BY db.broker_name
)
SELECT
    broker,
    policy_count,
    ROUND(earned_premium_inr, 2) AS earned_premium_inr,
    incurred_claims_count,
    ROUND(incurred_claims_inr, 2) AS incurred_claims_inr,
    ROUND(earned_premium_inr - incurred_claims_inr, 2) AS underwriting_margin_inr,
    ROUND(100.0 * incurred_claims_inr / earned_premium_inr, 2) AS loss_ratio_pct,
    ROUND(100.0 * incurred_claims_inr / SUM(incurred_claims_inr) OVER (), 2) AS share_of_claims_pct,
    RANK() OVER (ORDER BY (incurred_claims_inr / earned_premium_inr) DESC) AS loss_ratio_rank
FROM broker_totals
ORDER BY loss_ratio_pct DESC;
