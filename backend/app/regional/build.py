import argparse
import os
import sys
import time
import pandas as pd

from backend.app.regional.config import ARTIFACTS_DIR, PROCESSED_DIR, list_available_regions, load_region_config
from backend.app.regional.loaders import RegionalDataMissingError, load_real_bundle
from backend.app.regional.model import train_and_validate_regional_model
from backend.app.regional.pipeline import build_feature_table, save_feature_cache
from backend.app.regional.synthetic import generate_synthetic_bundle


def rebuild_national_10km_composite() -> str:
    """Combines 10 km pre-aggregated caches across all built regions into india_national_10km.parquet."""
    frames = []
    for rid in list_available_regions():
        cfg = load_region_config(rid)
        p10 = cfg.grid_cache_path(10)
        if os.path.exists(p10):
            df10 = pd.read_parquet(p10, engine="pyarrow")
            df10["region_id"] = rid
            frames.append(df10)
    os.makedirs(ARTIFACTS_DIR, exist_ok=True)
    out_path = os.path.join(ARTIFACTS_DIR, "india_national_10km.parquet")
    if frames:
        combined = pd.concat(frames, ignore_index=True)
        combined.to_parquet(out_path, index=False, engine="pyarrow")
        print(f"[National Composite] Saved {len(combined):,} aggregated 10km cells across {len(frames)} belts -> {out_path}")
    return out_path


def run_build(region_id: str, synthetic: bool = False, data_source: str = "public_real", fallback_synthetic: bool = False) -> int:
    t0 = time.time()
    config = load_region_config(region_id)
    print(f"[Regional Build] Region: {config.name} ({region_id})")
    print(f"[Regional Build] Projection: {config.projection_name}")

    if synthetic:
        effective_source = "synthetic"
        print("[Regional Build] Generating SYNTHETIC demo dataset (data_source='synthetic')...")
        bundle = generate_synthetic_bundle(config)
    else:
        effective_source = data_source
        print(f"[Regional Build] Loading real datasets (data_source='{effective_source}')...")
        try:
            bundle = load_real_bundle(config, data_source=effective_source)
        except RegionalDataMissingError as e:
            if fallback_synthetic:
                print(f"[Regional Build] Real files absent for '{region_id}', running synthetic fallback...")
                effective_source = "synthetic"
                bundle = generate_synthetic_bundle(config)
            else:
                print(f"\n[ERROR] {e}", file=sys.stderr)
                return 2

    print(
        f"[Regional Build] Ingested: {len(bundle.deposits)} deduplicated deposits, "
        f"{len(bundle.lithology)} lithology units, {len(bundle.lineaments)} lineaments."
    )

    print("[Regional Build] Building 1 km regional metric grid & extracting features...")
    features_df, deposits_df = build_feature_table(bundle, config)
    feat_path, dep_path = save_feature_cache(features_df, deposits_df, config)
    lin_path = os.path.join(PROCESSED_DIR, f"lineaments_{config.region_id}.geojson")
    bundle.lineaments.to_crs(config.geographic_crs).to_file(lin_path, driver="GeoJSON")
    print(f"[Regional Build] Cached {len(features_df):,} grid cells -> {feat_path}")

    print("[Regional Build] Running Spatial Block CV + LORO CV (50km buffer) & training multi-draw ensemble...")
    df_scored, artifact, val_report = train_and_validate_regional_model(
        features_df, config, data_source=effective_source
    )

    block_sum = val_report["spatial_block_cv"]["summary"]
    loro_sum = val_report["loro"]["summary"]
    elapsed = time.time() - t0

    print("\n" + "=" * 72)
    print(f" BUILD COMPLETE ({elapsed:.1f}s) | Version: {artifact['model_version']} | Source: {effective_source}")
    print("=" * 72)
    print(f" Total 1km Cells     : {len(df_scored):,}")
    print(f" Known Deposits      : {artifact['n_positives']} (deduplicated at {config.deduplicate_deposits_km} km)")
    print(f" Pseudo-Absence Draws: {artifact['n_draws']} draws x {artifact['n_negatives_per_draw']} pts (>= {config.pseudo_absence.exclusion_radius_km} km buffer)")
    print("-" * 72)
    print(" Spatial Block CV (50km blocks, >=50km train/test buffer):")
    for m_key in ["xgboost", "random_forest", "logistic_regression", "distance_baseline"]:
        ms = block_sum.get(m_key, {})
        print(
            f"   {m_key:<20} AUC={ms.get('mean_auc_roc', 0):.3f} | "
            f"PR-AUC={ms.get('mean_pr_auc', 0):.3f} | "
            f"Brier={ms.get('mean_brier_score', 0):.3f} | "
            f"Top10%={ms.get('mean_capture_top_10pct', 0):.1f}%"
        )
    print("-" * 72)
    print(" Leave-One-Region-Out (LORO) Transfer Summary:")
    for fold in val_report["loro"]["folds"]:
        xm = fold["models"]["xgboost"]
        dm = fold["models"]["distance_baseline"]
        print(
            f"   Test={fold['fold_name']:<15} ({fold['belt_relationship']}) | "
            f"XGB AUC={xm['auc_roc']:.3f} vs Dist AUC={dm['auc_roc']:.3f} | "
            f"Top10%={xm['capture_top_10pct']:.1f}% | MinSep={fold['min_train_test_separation_km']} km"
        )
    print("=" * 72)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build, validate, and score Regional Manganese Exploration Priority models."
    )
    parser.add_argument(
        "--region",
        default="maha_mp_odisha",
        help=f"Region ID config to build. Available: {list_available_regions()}",
    )
    parser.add_argument(
        "--all-regions",
        action="store_true",
        help="Build every configured Indian manganese belt region and update the 10 km national composite.",
    )
    parser.add_argument(
        "--synthetic",
        action="store_true",
        help="Use clearly-labeled synthetic demo dataset generator (data_source='synthetic').",
    )
    parser.add_argument(
        "--data-source",
        default="public_real",
        choices=["public_real", "uploaded"],
        help="Provenance tag when loading real datasets from data/regional/raw/<region>/.",
    )
    args = parser.parse_args()

    if args.all_regions:
        exit_code = 0
        for rid in list_available_regions():
            c = run_build(
                rid,
                synthetic=args.synthetic,
                data_source=args.data_source,
                fallback_synthetic=not args.synthetic,
            )
            if c != 0:
                exit_code = c
        rebuild_national_10km_composite()
        sys.exit(exit_code)

    code = run_build(args.region, synthetic=args.synthetic, data_source=args.data_source)
    rebuild_national_10km_composite()
    sys.exit(code)


if __name__ == "__main__":
    main()
