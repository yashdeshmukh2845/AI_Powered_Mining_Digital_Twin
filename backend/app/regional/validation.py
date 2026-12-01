from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score, roc_curve
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
import xgboost as xgb

from backend.app.regional.config import RegionConfig
from backend.app.regional.pipeline import MODEL_FEATURE_COLUMNS


def sample_pseudo_absences(
    df: pd.DataFrame,
    pos_indices: np.ndarray,
    exclusion_radius_km: float,
    n_negatives: int,
    seed: int,
    candidate_mask: Optional[np.ndarray] = None,
) -> np.ndarray:
    """
    Samples pseudo-absence cell indices strictly outside `exclusion_radius_km`
    from ALL known positive deposits.
    """
    pos_xy = df.loc[pos_indices, ["x_proj", "y_proj"]].values
    all_xy = df[["x_proj", "y_proj"]].values

    tree = cKDTree(pos_xy)
    dist_m, _ = tree.query(all_xy, k=1)
    dist_km = dist_m / 1000.0

    eligible = (df["is_deposit"].values == 0) & (dist_km >= exclusion_radius_km)
    if candidate_mask is not None:
        eligible &= candidate_mask

    eligible_idx = np.where(eligible)[0]
    if len(eligible_idx) == 0:
        raise ValueError(
            f"No eligible pseudo-absence cells found outside {exclusion_radius_km} km exclusion radius."
        )

    rng = np.random.default_rng(seed)
    n_pick = min(n_negatives, len(eligible_idx))
    chosen = rng.choice(eligible_idx, size=n_pick, replace=False)
    return np.sort(chosen)


class Float64XGBClassifier(xgb.XGBClassifier):
    """Ensures predict_proba returns float64 for scikit-learn sigmoid calibration."""

    def predict_proba(self, X, **kwargs):
        return super().predict_proba(X, **kwargs).astype(np.float64)


def _make_xgb_calibrated(scale_pos_weight: float, seed: int) -> CalibratedClassifierCV:
    """Shallow, strongly regularised XGBoost classifier with Platt sigmoid calibration."""
    base = Float64XGBClassifier(
        n_estimators=80,
        max_depth=3,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.75,
        reg_alpha=2.0,
        reg_lambda=6.0,
        min_child_weight=3,
        scale_pos_weight=scale_pos_weight,
        eval_metric="logloss",
        random_state=seed,
        n_jobs=1,
    )
    return CalibratedClassifierCV(base, method="sigmoid", cv=3)


def _make_rf_calibrated(seed: int) -> CalibratedClassifierCV:
    base = RandomForestClassifier(
        n_estimators=120,
        max_depth=6,
        min_samples_leaf=5,
        class_weight="balanced",
        random_state=seed,
        n_jobs=1,
    )
    return CalibratedClassifierCV(base, method="sigmoid", cv=3)


def _make_logreg_calibrated(seed: int) -> CalibratedClassifierCV:
    pipe = Pipeline([
        ("scaler", StandardScaler()),
        ("clf", LogisticRegression(C=0.5, class_weight="balanced", max_iter=1000, random_state=seed)),
    ])
    return CalibratedClassifierCV(pipe, method="sigmoid", cv=3)


def compute_train_only_distance_feature(
    train_pos_xy: np.ndarray, query_xy: np.ndarray
) -> np.ndarray:
    """
    Computes distance in km to nearest KNOWN deposit strictly from `train_pos_xy`
    (training-fold deposits ONLY) for the feature-free distance baseline.
    """
    tree = cKDTree(train_pos_xy)
    dist_m, _ = tree.query(query_xy, k=1)
    dist_km = dist_m / 1000.0
    # Transform to monotone proximity score input: -log1p(dist_km)
    return (-np.log1p(dist_km)).reshape(-1, 1)


def _compute_prediction_area_capture(
    test_region_scores: np.ndarray,
    test_pos_scores: np.ndarray,
    thresholds_pct: List[int] = [5, 10, 20, 30, 50, 75, 100],
) -> List[Dict[str, float]]:
    """
    Computes percentage of held-out positive deposits captured within the top X%
    of ranked area in the test fold region.
    """
    out = []
    for pct in thresholds_pct:
        if pct >= 100:
            captured = 100.0 if len(test_pos_scores) > 0 else 0.0
        elif len(test_region_scores) == 0 or len(test_pos_scores) == 0:
            captured = 0.0
        else:
            cutoff = np.percentile(test_region_scores, 100.0 - pct)
            captured = float(np.mean(test_pos_scores >= cutoff) * 100.0)
        out.append({"area_pct": float(pct), "capture_pct": round(captured, 2)})
    return out


def assign_spatial_blocks(df: pd.DataFrame, block_size_km: float, n_folds: int) -> np.ndarray:
    """Assigns deterministic spatial block fold IDs (0..n_folds-1) based on projected coordinates."""
    step_m = block_size_km * 1000.0
    bx = np.floor((df["x_proj"].values - df["x_proj"].values.min()) / step_m).astype(int)
    by = np.floor((df["y_proj"].values - df["y_proj"].values.min()) / step_m).astype(int)
    # Checkerboard / diagonal modulo hashing so adjacent blocks spread evenly across folds
    return ((bx * 3 + by * 7) % n_folds).astype(int)


def _evaluate_buffered_fold(
    df: pd.DataFrame,
    pos_indices: np.ndarray,
    neg_indices: np.ndarray,
    test_cell_mask: np.ndarray,
    buffer_km: float,
    seed: int,
) -> Optional[Dict[str, Any]]:
    """
    Runs all 4 models on one buffered spatial fold, guaranteeing:
      min distance between any labeled training cell and any labeled test cell >= buffer_km.
    """
    labeled_idx = np.concatenate([pos_indices, neg_indices])
    labeled_y = np.concatenate([np.ones(len(pos_indices), dtype=int), np.zeros(len(neg_indices), dtype=int)])

    is_test_labeled = test_cell_mask[labeled_idx]
    test_idx = labeled_idx[is_test_labeled]
    test_y = labeled_y[is_test_labeled]

    if len(np.unique(test_y)) < 2 or np.sum(test_y == 1) < 3 or np.sum(test_y == 0) < 3:
        return None

    test_xy = df.loc[test_idx, ["x_proj", "y_proj"]].values
    cand_train_mask = ~is_test_labeled
    cand_train_idx = labeled_idx[cand_train_mask]
    cand_train_y = labeled_y[cand_train_mask]
    cand_train_xy = df.loc[cand_train_idx, ["x_proj", "y_proj"]].values

    # Enforce strict metric buffer >= buffer_km between train and test labeled points
    test_tree = cKDTree(test_xy)
    dist_to_test_m, _ = test_tree.query(cand_train_xy, k=1)
    keep_train = (dist_to_test_m / 1000.0) >= buffer_km

    train_idx = cand_train_idx[keep_train]
    train_y = cand_train_y[keep_train]
    if len(np.unique(train_y)) < 2 or np.sum(train_y == 1) < 5 or np.sum(train_y == 0) < 5:
        return None

    train_xy = df.loc[train_idx, ["x_proj", "y_proj"]].values
    min_sep_km = float(cKDTree(test_xy).query(train_xy, k=1)[0].min() / 1000.0)

    X_train = df.loc[train_idx, MODEL_FEATURE_COLUMNS].values
    X_test = df.loc[test_idx, MODEL_FEATURE_COLUMNS].values

    # Test region background grid for Prediction-Area capture curve
    test_region_indices = np.where(test_cell_mask)[0]
    X_region = df.loc[test_region_indices, MODEL_FEATURE_COLUMNS].values
    test_pos_indices = test_idx[test_y == 1]
    X_test_pos = df.loc[test_pos_indices, MODEL_FEATURE_COLUMNS].values

    pos_cnt = max(int(np.sum(train_y == 1)), 1)
    neg_cnt = max(int(np.sum(train_y == 0)), 1)
    spw = float(neg_cnt / pos_cnt)

    models = {
        "xgboost": _make_xgb_calibrated(spw, seed),
        "random_forest": _make_rf_calibrated(seed),
        "logistic_regression": _make_logreg_calibrated(seed),
    }

    fold_metrics: Dict[str, Any] = {
        "n_train_pos": pos_cnt,
        "n_train_neg": neg_cnt,
        "n_test_pos": int(np.sum(test_y == 1)),
        "n_test_neg": int(np.sum(test_y == 0)),
        "min_train_test_separation_km": round(min_sep_km, 2),
        "models": {},
    }

    for name, mdl in models.items():
        mdl.fit(X_train, train_y)
        scores_test = mdl.predict_proba(X_test)[:, 1]
        scores_region = mdl.predict_proba(X_region)[:, 1]
        scores_pos = mdl.predict_proba(X_test_pos)[:, 1]

        pa_curve = _compute_prediction_area_capture(scores_region, scores_pos)
        pa_map = {int(p["area_pct"]): p["capture_pct"] for p in pa_curve}
        fpr, tpr, _ = roc_curve(test_y, scores_test)

        fold_metrics["models"][name] = {
            "auc_roc": round(float(roc_auc_score(test_y, scores_test)), 4),
            "pr_auc": round(float(average_precision_score(test_y, scores_test)), 4),
            "brier_score": round(float(brier_score_loss(test_y, scores_test)), 4),
            "capture_top_5pct": pa_map.get(5, 0.0),
            "capture_top_10pct": pa_map.get(10, 0.0),
            "capture_top_20pct": pa_map.get(20, 0.0),
            "pa_curve": pa_curve,
            "roc_fpr": [round(float(x), 4) for x in np.interp(np.linspace(0, 1, 21), np.linspace(0, 1, len(fpr)), fpr)],
            "roc_tpr": [round(float(x), 4) for x in np.interp(np.linspace(0, 1, 21), np.linspace(0, 1, len(tpr)), tpr)],
        }

    # Feature-free distance-only baseline (strictly computed from train-fold positives!)
    train_pos_xy = df.loc[train_idx[train_y == 1], ["x_proj", "y_proj"]].values
    d_train = compute_train_only_distance_feature(train_pos_xy, train_xy)
    d_test = compute_train_only_distance_feature(train_pos_xy, test_xy)
    d_region = compute_train_only_distance_feature(train_pos_xy, df.loc[test_region_indices, ["x_proj", "y_proj"]].values)
    d_test_pos = compute_train_only_distance_feature(train_pos_xy, df.loc[test_pos_indices, ["x_proj", "y_proj"]].values)

    dist_clf = LogisticRegression(class_weight="balanced", random_state=seed)
    dist_clf.fit(d_train, train_y)
    dist_scores_test = dist_clf.predict_proba(d_test)[:, 1]
    dist_scores_region = dist_clf.predict_proba(d_region)[:, 1]
    dist_scores_pos = dist_clf.predict_proba(d_test_pos)[:, 1]

    dist_pa = _compute_prediction_area_capture(dist_scores_region, dist_scores_pos)
    dist_pa_map = {int(p["area_pct"]): p["capture_pct"] for p in dist_pa}
    d_fpr, d_tpr, _ = roc_curve(test_y, dist_scores_test)

    fold_metrics["models"]["distance_baseline"] = {
        "auc_roc": round(float(roc_auc_score(test_y, dist_scores_test)), 4),
        "pr_auc": round(float(average_precision_score(test_y, dist_scores_test)), 4),
        "brier_score": round(float(brier_score_loss(test_y, dist_scores_test)), 4),
        "capture_top_5pct": dist_pa_map.get(5, 0.0),
        "capture_top_10pct": dist_pa_map.get(10, 0.0),
        "capture_top_20pct": dist_pa_map.get(20, 0.0),
        "pa_curve": dist_pa,
        "roc_fpr": [round(float(x), 4) for x in np.interp(np.linspace(0, 1, 21), np.linspace(0, 1, len(d_fpr)), d_fpr)],
        "roc_tpr": [round(float(x), 4) for x in np.interp(np.linspace(0, 1, 21), np.linspace(0, 1, len(d_tpr)), d_tpr)],
    }

    return fold_metrics


def _aggregate_draw_metrics(fold_draws: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Averages fold metrics across multiple pseudo-absence draws with mean & std."""
    model_names = ["xgboost", "random_forest", "logistic_regression", "distance_baseline"]
    summary: Dict[str, Any] = {
        "n_draws_evaluated": len(fold_draws),
        "min_train_test_separation_km": round(
            float(np.min([f["min_train_test_separation_km"] for f in fold_draws])), 2
        ),
        "n_test_pos": int(fold_draws[0]["n_test_pos"]),
        "n_test_neg": int(fold_draws[0]["n_test_neg"]),
        "models": {},
    }

    for m in model_names:
        aucs = [f["models"][m]["auc_roc"] for f in fold_draws]
        prs = [f["models"][m]["pr_auc"] for f in fold_draws]
        briers = [f["models"][m]["brier_score"] for f in fold_draws]
        c5 = [f["models"][m]["capture_top_5pct"] for f in fold_draws]
        c10 = [f["models"][m]["capture_top_10pct"] for f in fold_draws]
        c20 = [f["models"][m]["capture_top_20pct"] for f in fold_draws]

        # Average PA curves & ROC curves
        n_pa = len(fold_draws[0]["models"][m]["pa_curve"])
        avg_pa = [
            {
                "area_pct": fold_draws[0]["models"][m]["pa_curve"][i]["area_pct"],
                "capture_pct": round(float(np.mean([f["models"][m]["pa_curve"][i]["capture_pct"] for f in fold_draws])), 2),
            }
            for i in range(n_pa)
        ]
        avg_fpr = np.mean([f["models"][m]["roc_fpr"] for f in fold_draws], axis=0)
        avg_tpr = np.mean([f["models"][m]["roc_tpr"] for f in fold_draws], axis=0)

        summary["models"][m] = {
            "auc_roc": round(float(np.mean(aucs)), 4),
            "auc_roc_std": round(float(np.std(aucs)), 4),
            "pr_auc": round(float(np.mean(prs)), 4),
            "pr_auc_std": round(float(np.std(prs)), 4),
            "brier_score": round(float(np.mean(briers)), 4),
            "capture_top_5pct": round(float(np.mean(c5)), 2),
            "capture_top_10pct": round(float(np.mean(c10)), 2),
            "capture_top_20pct": round(float(np.mean(c20)), 2),
            "pa_curve": avg_pa,
            "roc_fpr": [round(float(x), 4) for x in avg_fpr],
            "roc_tpr": [round(float(x), 4) for x in avg_tpr],
        }
    return summary


def run_spatial_validation(df: pd.DataFrame, config: RegionConfig) -> Dict[str, Any]:
    """
    Runs full Leave-One-Region-Out (LORO) and Spatial Block CV (50 km blocks)
    with >= 50 km train/test spatial separation buffers, averaged over multiple
    pseudo-absence draws (`config.pseudo_absence.n_draws`).
    """
    pos_indices = np.where(df["is_deposit"].values == 1)[0]
    n_pos = len(pos_indices)
    n_neg = n_pos * config.pseudo_absence.negatives_per_positive
    n_draws = config.pseudo_absence.n_draws
    base_seed = config.pseudo_absence.random_seed
    buffer_km = config.spatial_cv.buffer_km

    # Generate multiple independent pseudo-absence draws strictly >= 25km from all positives
    draws: List[np.ndarray] = [
        sample_pseudo_absences(
            df=df,
            pos_indices=pos_indices,
            exclusion_radius_km=config.pseudo_absence.exclusion_radius_km,
            n_negatives=n_neg,
            seed=base_seed + d * 101,
        )
        for d in range(n_draws)
    ]

    # 1. Leave-One-Region-Out (LORO) CV
    loro_folds = []
    for rule in config.spatial_cv.loro_groups:
        test_mask = (df["sub_region"].values == rule.group_name)
        draw_results = []
        for d_idx, neg_idx in enumerate(draws):
            res = _evaluate_buffered_fold(
                df, pos_indices, neg_idx, test_mask, buffer_km, seed=base_seed + d_idx
            )
            if res is not None:
                draw_results.append(res)

        if draw_results:
            agg = _aggregate_draw_metrics(draw_results)
            agg["fold_name"] = rule.group_name
            agg["label"] = rule.label
            agg["belt_relationship"] = rule.belt_relationship
            loro_folds.append(agg)

    # 2. Spatial Block CV (50km x 50km blocks grouped into n_block_folds)
    block_ids = assign_spatial_blocks(
        df, config.spatial_cv.block_size_km, config.spatial_cv.n_block_folds
    )
    block_folds = []
    for f_id in range(config.spatial_cv.n_block_folds):
        test_mask = (block_ids == f_id)
        draw_results = []
        for d_idx, neg_idx in enumerate(draws):
            res = _evaluate_buffered_fold(
                df, pos_indices, neg_idx, test_mask, buffer_km, seed=base_seed + d_idx
            )
            if res is not None:
                draw_results.append(res)

        if draw_results:
            agg = _aggregate_draw_metrics(draw_results)
            agg["fold_name"] = f"block_fold_{f_id + 1}"
            block_folds.append(agg)

    def _summarize_cv(folds: List[Dict[str, Any]]) -> Dict[str, Any]:
        summary = {}
        for m in ["xgboost", "random_forest", "logistic_regression", "distance_baseline"]:
            if not folds:
                summary[m] = {}
                continue
            summary[m] = {
                "mean_auc_roc": round(float(np.mean([f["models"][m]["auc_roc"] for f in folds])), 4),
                "mean_pr_auc": round(float(np.mean([f["models"][m]["pr_auc"] for f in folds])), 4),
                "mean_brier_score": round(float(np.mean([f["models"][m]["brier_score"] for f in folds])), 4),
                "mean_capture_top_5pct": round(float(np.mean([f["models"][m]["capture_top_5pct"] for f in folds])), 2),
                "mean_capture_top_10pct": round(float(np.mean([f["models"][m]["capture_top_10pct"] for f in folds])), 2),
                "mean_capture_top_20pct": round(float(np.mean([f["models"][m]["capture_top_20pct"] for f in folds])), 2),
                "mean_pa_curve": [
                    {
                        "area_pct": folds[0]["models"][m]["pa_curve"][i]["area_pct"],
                        "capture_pct": round(float(np.mean([f["models"][m]["pa_curve"][i]["capture_pct"] for f in folds])), 2),
                    }
                    for i in range(len(folds[0]["models"][m]["pa_curve"]))
                ],
                "mean_roc_fpr": [round(float(x), 4) for x in np.mean([f["models"][m]["roc_fpr"] for f in folds], axis=0)],
                "mean_roc_tpr": [round(float(x), 4) for x in np.mean([f["models"][m]["roc_tpr"] for f in folds], axis=0)],
            }
        return summary

    loro_summary = _summarize_cv(loro_folds)
    block_summary = _summarize_cv(block_folds)

    xgb_auc = block_summary.get("xgboost", {}).get("mean_auc_roc", 0.0)
    dist_auc = block_summary.get("distance_baseline", {}).get("mean_auc_roc", 0.0)

    return {
        "region_id": config.region_id,
        "spatial_cv_rules": {
            "buffer_km": buffer_km,
            "block_size_km": config.spatial_cv.block_size_km,
            "n_pseudo_absence_draws": n_draws,
            "pseudo_absence_exclusion_radius_km": config.pseudo_absence.exclusion_radius_km,
            "loro_note": config.spatial_cv.loro_note,
        },
        "loro": {
            "folds": loro_folds,
            "summary": loro_summary,
        },
        "spatial_block_cv": {
            "folds": block_folds,
            "summary": block_summary,
        },
        "distance_baseline_comparison": {
            "block_cv_xgboost_auc": xgb_auc,
            "block_cv_distance_only_auc": dist_auc,
            "geology_auc_lift": round(xgb_auc - dist_auc, 4),
            "note": "Distance-only baseline computes distance strictly from training-fold known deposits inside each fold.",
        },
    }
