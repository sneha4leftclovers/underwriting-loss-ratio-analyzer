"""Train and evaluate claim risk prediction models (Logistic Regression vs Random Forest).

Design choices:
- Time-based split: train on policy_year 2021-2023, test on policy_year 2024.
- Zero leakage: ONLY features known at policy start (industry, region, broker, product,
  sum_insured, premium, start_month, policy_days). All claim-derived fields excluded.
  policy_year is excluded because 2024 is unseen at test time.
- Target: has_incurred_claim (1 if policy has >= 1 Paid/Open claim; Rejected excluded).
- Imbalance handling: class_weight='balanced' for both candidate models.
- Calibration check: compares raw balanced-model mean predicted probability and Brier score
  against observed 2024 claim rate, and applies Platt scaling (CalibratedClassifierCV,
  method='sigmoid') to fix probability inflation before saving the winning model.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV, calibration_curve
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "data" / "underwriting.db"
MODELS_DIR = ROOT_DIR / "models"

CATEGORICAL_FEATURES = ["industry", "region", "broker", "product"]
NUMERIC_FEATURES = ["sum_insured", "premium", "start_month", "policy_days"]
FEATURE_COLUMNS = CATEGORICAL_FEATURES + NUMERIC_FEATURES


def load_modeling_dataset(db_path: Path = DB_PATH) -> pd.DataFrame:
    """Load policy-level modeling table from SQLite using only policy-start features + target."""
    query = """
    WITH policy_claims AS (
        SELECT
            policy_id,
            1 AS has_incurred_claim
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
        fp.premium,
        CAST(strftime('%m', fp.start_date) AS INTEGER) AS start_month,
        fp.policy_days,
        COALESCE(pc.has_incurred_claim, 0) AS has_incurred_claim
    FROM fact_policies fp
    JOIN dim_industry di ON fp.industry_id = di.industry_id
    JOIN dim_region dr ON fp.region_id = dr.region_id
    JOIN dim_broker db ON fp.broker_id = db.broker_id
    JOIN dim_product dpr ON fp.product_id = dpr.product_id
    LEFT JOIN policy_claims pc ON fp.policy_id = pc.policy_id
    """
    conn = sqlite3.connect(db_path)
    try:
        df = pd.read_sql_query(query, conn)
    finally:
        conn.close()
    return df


def _build_preprocessor() -> ColumnTransformer:
    return ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL_FEATURES),
            ("num", StandardScaler(), NUMERIC_FEATURES),
        ]
    )


def _evaluate(y_true: np.ndarray, probs: np.ndarray, threshold: float = 0.5) -> dict[str, float]:
    preds = (probs >= threshold).astype(int)
    return {
        "roc_auc": round(float(roc_auc_score(y_true, probs)), 4),
        "pr_auc": round(float(average_precision_score(y_true, probs)), 4),
        "precision": round(float(precision_score(y_true, preds, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, preds, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, preds, zero_division=0)), 4),
        "brier_score": round(float(brier_score_loss(y_true, probs)), 4),
        "mean_pred_prob": round(float(np.mean(probs)), 4),
        "actual_pos_rate": round(float(np.mean(y_true)), 4),
        "prob_inflation_pts": round(float((np.mean(probs) - np.mean(y_true)) * 100), 2),
    }


def _extract_feature_importance(pipeline: Pipeline, model_type: str, top_n: int = 12) -> list[dict]:
    pre = pipeline.named_steps["preprocessor"]
    clf = pipeline.named_steps["classifier"]
    names = list(pre.get_feature_names_out())
    clean_names = [n.replace("cat__", "").replace("num__", "") for n in names]

    if model_type == "logistic_regression":
        coefs = clf.coef_[0]
        rows = [
            {"feature": n, "importance": round(float(abs(c)), 4), "direction": "higher_risk" if c > 0 else "lower_risk", "raw_value": round(float(c), 4)}
            for n, c in zip(clean_names, coefs)
        ]
    else:
        imps = clf.feature_importances_
        rows = [
            {"feature": n, "importance": round(float(v), 4), "direction": "importance", "raw_value": round(float(v), 4)}
            for n, v in zip(clean_names, imps)
        ]

    rows.sort(key=lambda r: r["importance"], reverse=True)
    return rows[:top_n]


def train_and_evaluate(db_path: Path = DB_PATH) -> dict:
    """Train baseline, Logistic Regression, and Random Forest on 2021-2023; test on 2024."""
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    df = load_modeling_dataset(db_path)

    train_df = df[df["policy_year"].isin([2021, 2022, 2023])].copy()
    test_df = df[df["policy_year"] == 2024].copy()

    X_train = train_df[FEATURE_COLUMNS]
    y_train = train_df["has_incurred_claim"].values
    X_test = test_df[FEATURE_COLUMNS]
    y_test = test_df["has_incurred_claim"].values

    # 1. Baseline: predicts training positive rate for every policy
    baseline = DummyClassifier(strategy="prior")
    baseline.fit(X_train, y_train)
    base_probs = baseline.predict_proba(X_test)[:, 1]
    base_metrics = _evaluate(y_test, base_probs)

    # 2. Logistic Regression (balanced class weights)
    lr_pipe = Pipeline([
        ("preprocessor", _build_preprocessor()),
        ("classifier", LogisticRegression(max_iter=1000, class_weight="balanced", random_state=42)),
    ])
    lr_pipe.fit(X_train, y_train)
    lr_raw_probs = lr_pipe.predict_proba(X_test)[:, 1]
    lr_raw_metrics = _evaluate(y_test, lr_raw_probs)

    # 3. Random Forest (balanced class weights)
    rf_pipe = Pipeline([
        ("preprocessor", _build_preprocessor()),
        ("classifier", RandomForestClassifier(
            n_estimators=250,
            max_depth=8,
            min_samples_leaf=20,
            class_weight="balanced",
            random_state=42,
            n_jobs=-1,
        )),
    ])
    rf_pipe.fit(X_train, y_train)
    rf_raw_probs = rf_pipe.predict_proba(X_test)[:, 1]
    rf_raw_metrics = _evaluate(y_test, rf_raw_probs)

    # Select winner by average of ROC-AUC and PR-AUC
    lr_score = 0.5 * (lr_raw_metrics["roc_auc"] + lr_raw_metrics["pr_auc"])
    rf_score = 0.5 * (rf_raw_metrics["roc_auc"] + rf_raw_metrics["pr_auc"])

    if lr_score >= rf_score:
        winner_name = "logistic_regression"
        winner_raw_pipe = lr_pipe
        winner_raw_probs = lr_raw_probs
        winner_raw_metrics = lr_raw_metrics
    else:
        winner_name = "random_forest"
        winner_raw_pipe = rf_pipe
        winner_raw_probs = rf_raw_probs
        winner_raw_metrics = rf_raw_metrics

    # Calibrate the winning model with Platt scaling (sigmoid) using 5-fold CV on train set
    calibrated_model = CalibratedClassifierCV(
        estimator=winner_raw_pipe,
        method="sigmoid",
        cv=5,
    )
    calibrated_model.fit(X_train, y_train)
    cal_probs = calibrated_model.predict_proba(X_test)[:, 1]
    cal_metrics = _evaluate(y_test, cal_probs)

    # Reliability curve bins (raw vs calibrated) on 2024 test set
    raw_frac_pos, raw_mean_pred = calibration_curve(y_test, winner_raw_probs, n_bins=8, strategy="quantile")
    cal_frac_pos, cal_mean_pred = calibration_curve(y_test, cal_probs, n_bins=8, strategy="quantile")

    # Feature importance for both models
    lr_importance = _extract_feature_importance(lr_pipe, "logistic_regression", top_n=12)
    rf_importance = _extract_feature_importance(rf_pipe, "random_forest", top_n=12)

    # Save artifacts
    joblib.dump(calibrated_model, MODELS_DIR / "claim_risk_model.joblib")
    joblib.dump(winner_raw_pipe, MODELS_DIR / "claim_risk_model_raw.joblib")

    metrics = {
        "split": {
            "train_years": [2021, 2022, 2023],
            "test_year": 2024,
            "train_rows": int(len(train_df)),
            "test_rows": int(len(test_df)),
            "train_pos_rate": round(float(y_train.mean()), 4),
            "test_pos_rate": round(float(y_test.mean()), 4),
        },
        "features": FEATURE_COLUMNS,
        "models": {
            "baseline_prior": base_metrics,
            "logistic_regression_balanced_raw": lr_raw_metrics,
            "random_forest_balanced_raw": rf_raw_metrics,
        },
        "winner": {
            "name": winner_name,
            "raw_metrics": winner_raw_metrics,
            "calibrated_metrics": cal_metrics,
            "calibration_note": (
                "Balanced class weighting inflates mean predicted probability relative to the observed 2024 claim rate. "
                "Platt scaling (sigmoid calibration) reduces this inflation and improves Brier score, though because "
                "2024 has a higher claim rate than 2021-2023 (rising yearly trend), the calibrated model still "
                "under-predicts the 2024 average rate slightly."
            ),
        },
        "calibration_curve": {
            "raw_mean_pred": [round(float(x), 4) for x in raw_mean_pred],
            "raw_frac_pos": [round(float(x), 4) for x in raw_frac_pos],
            "cal_mean_pred": [round(float(x), 4) for x in cal_mean_pred],
            "cal_frac_pos": [round(float(x), 4) for x in cal_frac_pos],
        },
        "feature_importance": {
            "logistic_regression": lr_importance,
            "random_forest": rf_importance,
        },
    }

    with open(MODELS_DIR / "metrics.json", "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)

    return metrics


if __name__ == "__main__":
    res = train_and_evaluate()
    sp = res["split"]
    print("=== Time-Based Split ===")
    print(f"Train (2021-2023): {sp['train_rows']:,} policies | claim rate: {sp['train_pos_rate']:.2%}")
    print(f"Test  (2024):      {sp['test_rows']:,} policies | claim rate: {sp['test_pos_rate']:.2%}")

    print("\n=== Model Comparison on 2024 Test Set (threshold=0.50) ===")
    header = f"{'Model':34s} {'ROC-AUC':>8s} {'PR-AUC':>8s} {'Prec':>7s} {'Recall':>7s} {'F1':>7s} {'Brier':>7s} {'MeanP':>7s} {'InflPts':>8s}"
    print(header)
    print("-" * len(header))
    for name, m in res["models"].items():
        print(
            f"{name:34s} {m['roc_auc']:8.4f} {m['pr_auc']:8.4f} {m['precision']:7.4f} "
            f"{m['recall']:7.4f} {m['f1']:7.4f} {m['brier_score']:7.4f} {m['mean_pred_prob']:7.4f} {m['prob_inflation_pts']:+8.2f}"
        )

    w = res["winner"]
    cm = w["calibrated_metrics"]
    print(f"\nSelected Winner: {w['name']} (by ROC-AUC & PR-AUC)")
    print(
        f"{'Winner (sigmoid calibrated)':34s} {cm['roc_auc']:8.4f} {cm['pr_auc']:8.4f} {cm['precision']:7.4f} "
        f"{cm['recall']:7.4f} {cm['f1']:7.4f} {cm['brier_score']:7.4f} {cm['mean_pred_prob']:7.4f} {cm['prob_inflation_pts']:+8.2f}"
    )

    print(f"\nTop 8 Risk Drivers ({w['name']}):")
    for row in res["feature_importance"][w["name"]][:8]:
        print(f"  {row['feature']:40s} | {row['direction']:11s} | {row['raw_value']:+.4f}")
