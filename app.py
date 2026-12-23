"""Underwriting Loss Ratio Analyzer — Streamlit Web App.

Reads from the committed SQLite star schema (data/underwriting.db) and trained
calibrated model (models/claim_risk_model.joblib). If those artifacts are missing
(e.g. on a fresh deploy), it runs the pipeline once automatically.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import joblib
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent
DB_PATH = ROOT_DIR / "data" / "underwriting.db"
MODEL_PATH = ROOT_DIR / "models" / "claim_risk_model.joblib"
METRICS_PATH = ROOT_DIR / "models" / "metrics.json"
SQL_DIR = ROOT_DIR / "sql"

st.set_page_config(
    page_title="Underwriting Loss Ratio Analyzer",
    page_icon="📊",
    layout="wide",
)


def fmt_inr(amount: float) -> str:
    """Format an INR number compactly using crore (Cr) / lakh (L) notation."""
    sign = "-" if amount < 0 else ""
    val = abs(amount)
    if val >= 1e7:
        return f"{sign}₹{val / 1e7:,.2f} Cr"
    if val >= 1e5:
        return f"{sign}₹{val / 1e5:,.2f} L"
    return f"{sign}₹{val:,.0f}"


def ensure_artifacts() -> None:
    """Generate database and model automatically if missing on first run."""
    if not DB_PATH.exists() or not MODEL_PATH.exists() or not METRICS_PATH.exists():
        import run as pipeline_run
        with st.spinner("First run: building database and training claim risk model..."):
            pipeline_run.main()


@st.cache_data
def load_policy_table() -> pd.DataFrame:
    """Load one row per policy with pre-aggregated incurred claims (is_incurred = 1)."""
    query = """
    WITH policy_claims AS (
        SELECT
            policy_id,
            COUNT(claim_id) AS incurred_claims_count,
            SUM(incurred_amount) AS incurred_claims_inr
        FROM fact_claims
        WHERE is_incurred = 1
        GROUP BY policy_id
    )
    SELECT
        fp.policy_id,
        fp.policy_year,
        di.industry_name AS industry,
        dr.region_name AS region,
        db.broker_name AS broker,
        dpr.product_name AS product,
        fp.sum_insured,
        fp.earned_premium,
        COALESCE(pc.incurred_claims_count, 0) AS incurred_claims_count,
        COALESCE(pc.incurred_claims_inr, 0.0) AS incurred_claims_inr
    FROM fact_policies fp
    JOIN dim_industry di ON fp.industry_id = di.industry_id
    JOIN dim_region dr ON fp.region_id = dr.region_id
    JOIN dim_broker db ON fp.broker_id = db.broker_id
    JOIN dim_product dpr ON fp.product_id = dpr.product_id
    LEFT JOIN policy_claims pc ON fp.policy_id = pc.policy_id
    """
    conn = sqlite3.connect(DB_PATH)
    try:
        return pd.read_sql_query(query, conn)
    finally:
        conn.close()


@st.cache_data
def load_sql_view(filename: str) -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    try:
        sql = (SQL_DIR / filename).read_text(encoding="utf-8")
        return pd.read_sql_query(sql, conn)
    finally:
        conn.close()


@st.cache_data
def load_status_counts() -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    try:
        return pd.read_sql_query(
            """
            SELECT
                status,
                is_incurred,
                COUNT(*) AS claim_count,
                ROUND(SUM(amount), 2) AS total_amount_inr
            FROM fact_claims
            GROUP BY status, is_incurred
            ORDER BY is_incurred DESC, claim_count DESC
            """,
            conn,
        )
    finally:
        conn.close()


@st.cache_data
def load_metrics() -> dict:
    with open(METRICS_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


@st.cache_resource
def load_model():
    return joblib.load(MODEL_PATH)


def main() -> None:
    ensure_artifacts()
    policies_df = load_policy_table()
    yearly_df = load_sql_view("06_yearly_trend.sql")
    segment_df = load_sql_view("08_segment_matrix.sql")
    broker_df = load_sql_view("03_loss_ratio_by_broker.sql")
    severity_df = load_sql_view("05_claim_severity.sql")
    status_df = load_status_counts()
    metrics = load_metrics()
    model = load_model()

    st.title("Underwriting Loss Ratio Analyzer")
    st.caption(
        "Spot loss-making casualty insurance segments, estimate claim risk for new policies, "
        "and act on pricing recommendations. All amounts are in INR (₹) using **synthetic data**."
    )

    with st.expander("Quick guide to insurance terms used in this app"):
        st.markdown(
            "- **Earned Premium**: The portion of policy premium collected for coverage already provided "
            "(all annual cohorts 2021–2024 are treated as fully earned in their policy year).\n"
            "- **Incurred Claims**: Total claim costs the insurer expects to pay = **Paid + Open** claims. "
            "**Rejected** claims are excluded.\n"
            "- **Loss Ratio**: `Incurred Claims ÷ Earned Premium × 100`. Above **100%** means claims exceed "
            "premium collected (underwriting loss before expenses). A typical target is **65%–70%**.\n"
            "- **Claim Frequency**: Number of incurred claims per 100 policies.\n"
            "- **Claim Severity**: Average INR payout/reserve per incurred claim.\n"
            "- **Sum Insured**: Maximum INR amount the policy covers."
        )

    tab_overview, tab_segments, tab_risk, tab_recs = st.tabs([
        "Overview",
        "Segments",
        "Risk Check",
        "Recommendations",
    ])

    # ------------------------------------------------------------------
    # TAB 1: OVERVIEW
    # ------------------------------------------------------------------
    with tab_overview:
        total_policies = len(policies_df)
        total_premium = float(policies_df["earned_premium"].sum())
        total_claims_cnt = int(policies_df["incurred_claims_count"].sum())
        total_incurred = float(policies_df["incurred_claims_inr"].sum())
        loss_ratio = (total_incurred / total_premium * 100.0) if total_premium > 0 else 0.0
        frequency = (total_claims_cnt / total_policies * 100.0) if total_policies > 0 else 0.0
        avg_severity = (total_incurred / total_claims_cnt) if total_claims_cnt > 0 else 0.0

        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Policies", f"{total_policies:,}")
        c2.metric("Earned Premium", fmt_inr(total_premium))
        c3.metric("Incurred Claims", fmt_inr(total_incurred))
        c4.metric("Loss Ratio", f"{loss_ratio:.1f}%", help="Incurred Claims / Earned Premium")
        c5.metric("Frequency / 100", f"{frequency:.1f}", f"Avg severity {fmt_inr(avg_severity)}", delta_color="off")

        st.subheader("Yearly Loss Ratio Trend (by Policy Year)")
        fig_trend = go.Figure()
        fig_trend.add_trace(go.Bar(
            x=yearly_df["policy_year"].astype(str),
            y=yearly_df["earned_premium_inr"] / 1e7,
            name="Earned Premium (₹ Cr)",
            marker_color="#4C78A8",
            opacity=0.6,
            yaxis="y2",
        ))
        fig_trend.add_trace(go.Scatter(
            x=yearly_df["policy_year"].astype(str),
            y=yearly_df["loss_ratio_pct"],
            name="Loss Ratio (%)",
            mode="lines+markers+text",
            text=[f"{v:.1f}%" for v in yearly_df["loss_ratio_pct"]],
            textposition="top center",
            line=dict(color="#E45756", width=3),
            marker=dict(size=9),
        ))
        fig_trend.add_hline(
            y=100,
            line_dash="dash",
            line_color="#555555",
            annotation_text="100% Breakeven (claims = premium)",
            annotation_position="bottom right",
        )
        fig_trend.update_layout(
            height=380,
            margin=dict(l=20, r=20, t=30, b=20),
            xaxis=dict(title="Policy Year", type="category"),
            yaxis=dict(title="Loss Ratio (%)", rangemode="tozero"),
            yaxis2=dict(title="Earned Premium (₹ Cr)", overlaying="y", side="right", showgrid=False, rangemode="tozero"),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        st.plotly_chart(fig_trend, use_container_width=True)

        col_a, col_b = st.columns([3, 2])
        with col_a:
            st.markdown("**Yearly Metrics Summary**")
            disp_yearly = yearly_df[[
                "policy_year", "policy_count", "earned_premium_inr",
                "incurred_claims_count", "incurred_claims_inr",
                "claims_per_100_policies", "avg_severity_inr", "loss_ratio_pct",
            ]].copy()
            disp_yearly.columns = [
                "Policy Year", "Policies", "Earned Premium", "Claims",
                "Incurred Claims", "Freq / 100", "Avg Severity", "Loss Ratio (%)",
            ]
            disp_yearly["Earned Premium"] = disp_yearly["Earned Premium"].map(fmt_inr)
            disp_yearly["Incurred Claims"] = disp_yearly["Incurred Claims"].map(fmt_inr)
            disp_yearly["Avg Severity"] = disp_yearly["Avg Severity"].map(fmt_inr)
            st.dataframe(disp_yearly, hide_index=True, use_container_width=True)

        with col_b:
            st.markdown("**How Claim Status Is Treated**")
            disp_status = status_df.copy()
            disp_status["Treatment"] = disp_status["is_incurred"].map({1: "Included", 0: "Excluded"})
            disp_status["Total Amount"] = disp_status["total_amount_inr"].map(fmt_inr)
            disp_status = disp_status[["status", "claim_count", "Total Amount", "Treatment"]]
            disp_status.columns = ["Status", "Claims", "Raw Amount", "In Loss Ratio?"]
            st.dataframe(disp_status, hide_index=True, use_container_width=True)
            st.caption("Loss ratio counts only **Paid + Open** claims (`is_incurred = 1`). Rejected claims are excluded.")

    # ------------------------------------------------------------------
    # TAB 2: SEGMENTS
    # ------------------------------------------------------------------
    with tab_segments:
        st.subheader("Segment Loss Ratio Heatmap & Broker Ranking")
        f1, f2, f3, f4 = st.columns(4)
        sel_years = f1.multiselect(
            "Policy Year",
            sorted(policies_df["policy_year"].unique()),
            default=sorted(policies_df["policy_year"].unique()),
        )
        sel_products = f2.multiselect(
            "Product",
            sorted(policies_df["product"].unique()),
            default=sorted(policies_df["product"].unique()),
        )
        sel_regions = f3.multiselect(
            "Region",
            sorted(policies_df["region"].unique()),
            default=sorted(policies_df["region"].unique()),
        )
        sel_industries = f4.multiselect(
            "Industry",
            sorted(policies_df["industry"].unique()),
            default=sorted(policies_df["industry"].unique()),
        )

        filtered = policies_df[
            policies_df["policy_year"].isin(sel_years)
            & policies_df["product"].isin(sel_products)
            & policies_df["region"].isin(sel_regions)
            & policies_df["industry"].isin(sel_industries)
        ]

        if filtered.empty:
            st.warning("No policies match the selected filters. Widen at least one filter above.")
        else:
            filt_prem = float(filtered["earned_premium"].sum())
            filt_inc = float(filtered["incurred_claims_inr"].sum())
            filt_lr = (filt_inc / filt_prem * 100.0) if filt_prem > 0 else 0.0
            st.info(
                f"Filtered view: **{len(filtered):,}** policies | Earned Premium **{fmt_inr(filt_prem)}** | "
                f"Incurred Claims **{fmt_inr(filt_inc)}** | Loss Ratio **{filt_lr:.1f}%**"
            )

            # Industry x Region Heatmap
            seg_agg = (
                filtered.groupby(["industry", "region"], as_index=False)
                .agg(
                    policies=("policy_id", "count"),
                    earned_premium=("earned_premium", "sum"),
                    incurred_claims=("incurred_claims_inr", "sum"),
                )
            )
            seg_agg["loss_ratio_pct"] = (seg_agg["incurred_claims"] / seg_agg["earned_premium"] * 100.0).round(1)
            pivot = seg_agg.pivot(index="industry", columns="region", values="loss_ratio_pct")

            max_lr = max(120.0, float(pivot.max().max()))
            breakeven_pos = min(0.95, 100.0 / max_lr)
            hm_colorscale = [
                [0.0, "#2E8B57"],
                [breakeven_pos, "#F7E9A0"],
                [1.0, "#D9534F"],
            ]
            fig_hm = px.imshow(
                pivot,
                text_auto=".1f",
                aspect="auto",
                zmin=0,
                zmax=max_lr,
                color_continuous_scale=hm_colorscale,
                labels=dict(x="Region", y="Industry", color="Loss Ratio (%)"),
                title="Loss Ratio (%) by Industry × Region (Red > 100% = Losing Money)",
            )
            fig_hm.update_layout(height=380, margin=dict(l=20, r=20, t=50, b=20))
            st.plotly_chart(fig_hm, use_container_width=True)

            # Broker Ranking
            brk_agg = (
                filtered.groupby("broker", as_index=False)
                .agg(
                    policies=("policy_id", "count"),
                    earned_premium=("earned_premium", "sum"),
                    incurred_claims=("incurred_claims_inr", "sum"),
                    claim_count=("incurred_claims_count", "sum"),
                )
            )
            brk_agg["loss_ratio_pct"] = (brk_agg["incurred_claims"] / brk_agg["earned_premium"] * 100.0).round(1)
            brk_agg["margin_inr"] = brk_agg["earned_premium"] - brk_agg["incurred_claims"]
            brk_agg = brk_agg.sort_values("loss_ratio_pct", ascending=True)

            col_b1, col_b2 = st.columns([3, 2])
            with col_b1:
                fig_brk = px.bar(
                    brk_agg,
                    x="loss_ratio_pct",
                    y="broker",
                    orientation="h",
                    text="loss_ratio_pct",
                    color="loss_ratio_pct",
                    color_continuous_scale=["#2E8B57", "#F0AD4E", "#D9534F"],
                    labels={"loss_ratio_pct": "Loss Ratio (%)", "broker": "Broker"},
                    title="Broker Ranking by Loss Ratio (Filtered)",
                )
                fig_brk.update_traces(texttemplate="%{text:.1f}%", textposition="outside")
                fig_brk.update_layout(height=360, margin=dict(l=20, r=40, t=50, b=20), coloraxis_showscale=False)
                st.plotly_chart(fig_brk, use_container_width=True)

            with col_b2:
                st.markdown("**Broker Summary Table**")
                disp_brk = brk_agg.sort_values("loss_ratio_pct", ascending=False)[[
                    "broker", "policies", "earned_premium", "incurred_claims", "margin_inr", "loss_ratio_pct"
                ]].copy()
                disp_brk["earned_premium"] = disp_brk["earned_premium"].map(fmt_inr)
                disp_brk["incurred_claims"] = disp_brk["incurred_claims"].map(fmt_inr)
                disp_brk["margin_inr"] = disp_brk["margin_inr"].map(fmt_inr)
                disp_brk.columns = ["Broker", "Policies", "Earned Prem.", "Incurred", "Margin", "LR (%)"]
                st.dataframe(disp_brk, hide_index=True, use_container_width=True)

    # ------------------------------------------------------------------
    # TAB 3: RISK CHECK
    # ------------------------------------------------------------------
    with tab_risk:
        st.subheader("New Policy Risk Check")
        st.write(
            "Enter details known **at policy start** to estimate the probability of at least one incurred claim "
            "(Paid or Open) during the policy year. No claim-derived fields are used."
        )

        train_avg = float(metrics["split"]["train_pos_rate"])
        test_2024_avg = float(metrics["split"]["test_pos_rate"])
        cal_metrics = metrics["winner"]["calibrated_metrics"]
        raw_metrics = metrics["winner"]["raw_metrics"]

        low_cut = train_avg * 0.85
        high_cut = train_avg * 1.25

        with st.form("risk_check_form"):
            r1, r2, r3 = st.columns(3)
            in_industry = r1.selectbox("Industry", sorted(policies_df["industry"].unique()))
            in_region = r2.selectbox("Region", sorted(policies_df["region"].unique()))
            in_broker = r3.selectbox("Broker", sorted(policies_df["broker"].unique()))

            r4, r5, r6 = st.columns(3)
            in_product = r4.selectbox("Product", sorted(policies_df["product"].unique()))
            in_si = r5.number_input("Sum Insured (₹)", min_value=500_000, max_value=50_000_000, value=5_000_000, step=500_000)
            in_premium = r6.number_input("Annual Premium (₹)", min_value=5_000, max_value=2_000_000, value=50_000, step=5_000)

            r7, r8 = st.columns(2)
            in_month = r7.slider("Policy Start Month", 1, 12, 6)
            in_days = r8.number_input("Policy Term (Days)", min_value=30, max_value=366, value=365)

            submitted = st.form_submit_button("Check Claim Risk", type="primary")

        if submitted or True:
            input_df = pd.DataFrame([{
                "industry": in_industry,
                "region": in_region,
                "broker": in_broker,
                "product": in_product,
                "sum_insured": float(in_si),
                "premium": float(in_premium),
                "start_month": int(in_month),
                "policy_days": int(in_days),
            }])
            prob = float(model.predict_proba(input_df)[0, 1])

            if prob < low_cut:
                tier, tier_color = "LOW", "#2E8B57"
            elif prob <= high_cut:
                tier, tier_color = "MEDIUM", "#D9822B"
            else:
                tier, tier_color = "HIGH", "#D9534F"

            ratio_to_avg = prob / train_avg if train_avg > 0 else 1.0

            m1, m2, m3 = st.columns(3)
            m1.metric("Estimated Claim Probability", f"{prob * 100:.1f}%")
            m2.metric(
                "Risk Tier (vs. Training Avg)",
                tier,
                f"{ratio_to_avg:.2f}× training avg ({train_avg * 100:.1f}%)",
                delta_color="off",
            )

            seg_match = segment_df[
                (segment_df["industry"] == in_industry) & (segment_df["region"] == in_region)
            ]
            if not seg_match.empty:
                seg_lr = float(seg_match.iloc[0]["loss_ratio_pct"])
                seg_n = int(seg_match.iloc[0]["policy_count"])
                m3.metric(
                    f"Historical LR: {in_industry} × {in_region}",
                    f"{seg_lr:.1f}%",
                    f"{seg_n:,} past policies",
                    delta_color="off",
                )

            st.caption(
                f"Risk tiers are benchmarked **relative to the 2021–2023 training average ({train_avg * 100:.1f}%)**, "
                f"not a 50% cutoff: **Low** (< {low_cut * 100:.1f}%), "
                f"**Medium** ({low_cut * 100:.1f}%–{high_cut * 100:.1f}%), "
                f"**High** (> {high_cut * 100:.1f}%)."
            )

            st.markdown("**Main Model Risk Drivers (Global Random Forest Feature Importance)**")
            fi_df = pd.DataFrame(metrics["feature_importance"]["random_forest"]).head(8)
            fi_df = fi_df.sort_values("importance", ascending=True)
            fig_fi = px.bar(
                fi_df,
                x="importance",
                y="feature",
                orientation="h",
                labels={"importance": "Importance Weight", "feature": "Policy-Start Feature"},
                color_discrete_sequence=[tier_color],
            )
            fig_fi.update_layout(height=300, margin=dict(l=20, r=20, t=10, b=20))
            st.plotly_chart(fig_fi, use_container_width=True)

        st.warning(
            f"**Model Limitations (Read Honestly):**\n"
            f"- **Modest ranking skill:** On the unseen 2024 test set, the winning calibrated Random Forest achieved "
            f"**ROC-AUC = {cal_metrics['roc_auc']:.2f}** and **PR-AUC = {cal_metrics['pr_auc']:.2f}** "
            f"(vs. baseline ROC-AUC 0.50, PR-AUC {metrics['models']['baseline_prior']['pr_auc']:.2f}). "
            f"Use this tool for **risk tiering**, not automated rejection.\n"
            f"- **Calibration & class-imbalance note:** Raw `class_weight='balanced'` inflated predicted probabilities "
            f"to **{raw_metrics['mean_pred_prob'] * 100:.1f}%** (Brier {raw_metrics['brier_score']:.3f}). "
            f"Sigmoid calibration brought mean probability down to **{cal_metrics['mean_pred_prob'] * 100:.1f}%** "
            f"(Brier **{cal_metrics['brier_score']:.3f}**, better than baseline {metrics['models']['baseline_prior']['brier_score']:.3f}).\n"
            f"- **Trend drift:** Because claims rose over time (2021–2023 avg **{train_avg * 100:.1f}%** vs. "
            f"2024 actual **{test_2024_avg * 100:.1f}%**), calibrated probabilities likely understate future claim rates "
            f"unless paired with a yearly trend adjustment.\n"
            f"- **Synthetic data:** Trained on generated INR casualty data; not validated on real insurer records."
        )

    # ------------------------------------------------------------------
    # TAB 4: RECOMMENDATIONS
    # ------------------------------------------------------------------
    with tab_recs:
        st.subheader("3 Data-Backed Pricing & Underwriting Actions")
        st.write("Every number below is computed directly from the SQLite star schema.")

        target_lr = 70.0
        top3 = segment_df.head(3).copy()
        top3_prem = float(top3["earned_premium_inr"].sum())
        top3_inc = float(top3["incurred_claims_inr"].sum())
        top3_lr = (top3_inc / top3_prem * 100.0) if top3_prem > 0 else 0.0
        top3_margin = top3_prem - top3_inc
        required_prem_top3 = top3_inc / (target_lr / 100.0)
        uplift_pct_top3 = (required_prem_top3 / top3_prem - 1.0) * 100.0 if top3_prem > 0 else 0.0

        # Action 1
        with st.container(border=True):
            st.markdown("### 1. Take a Balanced Action Package on the Top 3 Loss-Making Segments")
            st.markdown(
                f"Together, the 3 worst segments hold **{top3['policy_count'].sum():,} policies** "
                f"({fmt_inr(top3_prem)} earned premium) but incurred **{fmt_inr(top3_inc)}** in claims — "
                f"a combined **{top3_lr:.1f}% loss ratio** and **{fmt_inr(top3_margin)} underwriting loss**."
            )
            t3_disp = top3[[
                "industry", "region", "policy_count", "earned_premium_inr",
                "incurred_claims_inr", "underwriting_margin_inr", "loss_ratio_pct",
            ]].copy()
            t3_disp["Theoretical Uplift (70% LR)"] = t3_disp["loss_ratio_pct"].map(
                lambda lr: f"+{((lr / target_lr) - 1) * 100:.0f}%"
            )
            t3_disp["earned_premium_inr"] = t3_disp["earned_premium_inr"].map(fmt_inr)
            t3_disp["incurred_claims_inr"] = t3_disp["incurred_claims_inr"].map(fmt_inr)
            t3_disp["underwriting_margin_inr"] = t3_disp["underwriting_margin_inr"].map(fmt_inr)
            t3_disp.columns = [
                "Industry", "Region", "Policies", "Earned Prem.", "Incurred Claims",
                "Margin", "Loss Ratio (%)", "Theoretical Uplift (70% LR)",
            ]
            st.dataframe(t3_disp, hide_index=True, use_container_width=True)
            st.caption(
                f"Purely mathematically, reaching a {target_lr:.0f}% target loss ratio by price alone implies a "
                f"**theoretical +{uplift_pct_top3:.0f}% combined premium uplift**. Because a one-time hike of that size "
                f"is rarely marketable, pair it with risk controls below."
            )
            st.markdown(
                "**Recommended mix for extreme segments:**\n"
                "- **Phased price increases:** apply staged rate adjustments over 2–3 renewal cycles rather than one shock hike.\n"
                "- **Tighter underwriting:** require safety audits, loss-history review, and senior underwriter approval on new/renewal quotes.\n"
                "- **Higher deductibles:** increase policy deductibles to reduce small, frequent claims and improve risk sharing.\n"
                "- **Sum insured limits:** cap maximum payout exposure (or add sub-limits) for high-severity risks.\n"
                "- **Exposure review:** trim concentration in the worst industry × region pockets and non-renew persistently unprofitable accounts."
            )

        # Action 2
        worst_brk = broker_df.iloc[0]
        best_brk = broker_df.iloc[-1]
        lr_gap = float(worst_brk["loss_ratio_pct"]) - float(best_brk["loss_ratio_pct"])
        with st.container(border=True):
            st.markdown(f"### 2. Audit Pricing & Risk Mix for {worst_brk['broker']}")
            st.markdown(
                f"**{worst_brk['broker']}** has the highest broker loss ratio at **{worst_brk['loss_ratio_pct']:.1f}%** "
                f"across **{int(worst_brk['policy_count']):,} policies** ({fmt_inr(worst_brk['earned_premium_inr'])} earned premium, "
                f"{fmt_inr(worst_brk['incurred_claims_inr'])} incurred claims) — **{lr_gap:.1f} percentage points worse** "
                f"than best-performing broker **{best_brk['broker']}** ({best_brk['loss_ratio_pct']:.1f}%)."
            )
            st.markdown(
                "- **Action:** Review renewal terms, remove discretionary rate discounts, and require senior underwriter "
                "sign-off on high-severity industries submitted through this broker until loss ratio falls below 75%."
            )

        # Action 3
        y_first = yearly_df.iloc[0]
        y_last = yearly_df.iloc[-1]
        lr_jump = float(y_last["loss_ratio_pct"]) - float(y_first["loss_ratio_pct"])
        top_cause = (
            severity_df.groupby("cause", as_index=False)["total_incurred_inr"]
            .sum()
            .sort_values("total_incurred_inr", ascending=False)
            .iloc[0]
        )
        with st.container(border=True):
            st.markdown("### 3. Add an Annual Trend-Rate Adjustment & Target Top Claim Causes")
            st.markdown(
                f"Portfolio loss ratio rose **+{lr_jump:.1f} percentage points** from **{y_first['loss_ratio_pct']:.1f}%** "
                f"in **{int(y_first['policy_year'])}** to **{y_last['loss_ratio_pct']:.1f}%** in **{int(y_last['policy_year'])}** "
                f"(frequency climbed from {y_first['claims_per_100_policies']:.1f} to {y_last['claims_per_100_policies']:.1f} "
                f"claims per 100 policies; average severity rose from {fmt_inr(y_first['avg_severity_inr'])} "
                f"to {fmt_inr(y_last['avg_severity_inr'])})."
            )
            st.markdown(
                f"- **Action:** Build annual inflation/trend loading into renewal pricing instead of using static multi-year rates, "
                f"and prioritize loss-control inspections for **{top_cause['cause']}**, which alone drives "
                f"**{fmt_inr(top_cause['total_incurred_inr'])}** in total incurred losses."
            )


if __name__ == "__main__":
    main()
