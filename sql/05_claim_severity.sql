-- 05_claim_severity.sql
-- Purpose: Average, minimum, and maximum incurred claim severity (INR) by cause and industry.
-- Counts only is_incurred = 1 (Paid + Open; Rejected excluded).

WITH incurred_claims_detail AS (
    SELECT
        fc.claim_id,
        fc.cause,
        di.industry_name AS industry,
        fc.incurred_amount
    FROM fact_claims fc
    JOIN fact_policies fp ON fc.policy_id = fp.policy_id
    JOIN dim_industry di ON fp.industry_id = di.industry_id
    WHERE fc.is_incurred = 1
),
severity_summary AS (
    SELECT
        industry,
        cause,
        COUNT(claim_id) AS incurred_claims_count,
        SUM(incurred_amount) AS total_incurred_inr,
        AVG(incurred_amount) AS avg_severity_inr,
        MAX(incurred_amount) AS max_severity_inr
    FROM incurred_claims_detail
    GROUP BY industry, cause
)
SELECT
    industry,
    cause,
    incurred_claims_count,
    ROUND(total_incurred_inr, 2) AS total_incurred_inr,
    ROUND(avg_severity_inr, 2) AS avg_severity_inr,
    ROUND(max_severity_inr, 2) AS max_severity_inr,
    RANK() OVER (PARTITION BY industry ORDER BY avg_severity_inr DESC) AS severity_rank_in_industry
FROM severity_summary
ORDER BY avg_severity_inr DESC;
