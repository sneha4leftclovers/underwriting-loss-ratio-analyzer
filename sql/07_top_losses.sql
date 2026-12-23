-- 07_top_losses.sql
-- Purpose: Top 20 largest incurred claims (is_incurred = 1: Paid + Open; Rejected excluded)
-- with policy context and running share of total portfolio incurred losses.

WITH total_loss AS (
    SELECT SUM(incurred_amount) AS portfolio_incurred_inr
    FROM fact_claims
    WHERE is_incurred = 1
),
ranked_claims AS (
    SELECT
        fc.claim_id,
        fc.policy_id,
        fp.policy_year,
        di.industry_name AS industry,
        dr.region_name AS region,
        db.broker_name AS broker,
        dpr.product_name AS product,
        fc.cause,
        fc.status,
        fc.claim_date,
        fp.earned_premium,
        fc.incurred_amount,
        ROW_NUMBER() OVER (ORDER BY fc.incurred_amount DESC) AS loss_rank,
        SUM(fc.incurred_amount) OVER (ORDER BY fc.incurred_amount DESC) AS cumulative_incurred_inr
    FROM fact_claims fc
    JOIN fact_policies fp ON fc.policy_id = fp.policy_id
    JOIN dim_industry di ON fp.industry_id = di.industry_id
    JOIN dim_region dr ON fp.region_id = dr.region_id
    JOIN dim_broker db ON fp.broker_id = db.broker_id
    JOIN dim_product dpr ON fp.product_id = dpr.product_id
    WHERE fc.is_incurred = 1
)
SELECT
    rc.loss_rank,
    rc.claim_id,
    rc.policy_id,
    rc.policy_year,
    rc.industry,
    rc.region,
    rc.broker,
    rc.product,
    rc.cause,
    rc.status,
    rc.claim_date,
    ROUND(rc.incurred_amount, 2) AS incurred_amount_inr,
    ROUND(rc.earned_premium, 2) AS policy_earned_premium_inr,
    ROUND(100.0 * rc.cumulative_incurred_inr / tl.portfolio_incurred_inr, 2) AS cumulative_pct_of_losses
FROM ranked_claims rc
CROSS JOIN total_loss tl
WHERE rc.loss_rank <= 20
ORDER BY rc.loss_rank;
