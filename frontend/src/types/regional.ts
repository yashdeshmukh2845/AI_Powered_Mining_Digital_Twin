export interface RegionalInfo {
  region_id: string;
  name: string;
  description: string;
  projection_name: string;
  bbox: [number, number, number, number]; // [min_lon, min_lat, max_lon, max_lat]
  grid_resolution_km: number;
  disclaimer: string;
  is_built: boolean;
  data_source: 'public_real' | 'uploaded' | 'synthetic' | null;
  model_version: string | null;
  last_trained: string | null;
  total_cells: number;
  num_deposits: number;
  num_pseudo_absences_per_draw: number;
}

export interface ShapDriverItem {
  feature: string;
  display_name: string;
  value: number;
  direction: 'increases_priority' | 'decreases_priority';
  relative_magnitude_pct: number;
  shap_margin: number;
  narrative: string;
}

export interface CellExplainResponse {
  cell_id: string;
  centroid_lon: number;
  centroid_lat: number;
  sub_region: string;
  priority_score: number;
  priority_percentile: number;
  low_confidence_cover: boolean;
  confidence_flag: string;
  top_drivers: string[];
  shap_contributions: ShapDriverItem[];
  features: Record<string, number>;
  nearest_moil_mine_id: string | null;
  nearest_moil_mine_dist_km: number | null;
  data_source: 'public_real' | 'uploaded' | 'synthetic';
  disclaimer: string;
}

export interface RegionalModelMetrics {
  auc_roc: number;
  auc_roc_std?: number;
  pr_auc: number;
  pr_auc_std?: number;
  brier_score: number;
  capture_top_5pct: number;
  capture_top_10pct: number;
  capture_top_20pct: number;
  pa_curve: Array<{ area_pct: number; capture_pct: number }>;
  roc_fpr: number[];
  roc_tpr: number[];
}

export interface RegionalModelSummary {
  mean_auc_roc: number;
  mean_pr_auc: number;
  mean_brier_score: number;
  mean_capture_top_5pct: number;
  mean_capture_top_10pct: number;
  mean_capture_top_20pct: number;
  mean_pa_curve: Array<{ area_pct: number; capture_pct: number }>;
  mean_roc_fpr: number[];
  mean_roc_tpr: number[];
}

export interface LoroFoldResult {
  fold_name: string;
  label: string;
  belt_relationship: 'within_sausar_belt' | 'cross_belt_transfer';
  n_draws_evaluated: number;
  min_train_test_separation_km: number;
  n_test_pos: number;
  n_test_neg: number;
  models: {
    xgboost: RegionalModelMetrics;
    random_forest: RegionalModelMetrics;
    logistic_regression: RegionalModelMetrics;
    distance_baseline: RegionalModelMetrics;
  };
}

export interface RegionalValidationResponse {
  region_id: string;
  model_version: string;
  trained_at: string;
  git_hash: string;
  data_source: 'public_real' | 'uploaded' | 'synthetic';
  synthetic_notice: string | null;
  n_positives: number;
  n_negatives_per_draw: number;
  total_grid_cells: number;
  disclaimer: string;
  spatial_cv_rules: {
    buffer_km: number;
    block_size_km: number;
    n_pseudo_absence_draws: number;
    pseudo_absence_exclusion_radius_km: number;
    loro_note: string;
  };
  loro: {
    folds: LoroFoldResult[];
    summary: Record<string, RegionalModelSummary>;
  };
  spatial_block_cv: {
    folds: Array<any>;
    summary: Record<string, RegionalModelSummary>;
  };
  distance_baseline_comparison: {
    block_cv_xgboost_auc: number;
    block_cv_distance_only_auc: number;
    geology_auc_lift: number;
    note: string;
  };
  feature_importance: Array<{
    feature: string;
    display_name: string;
    mean_abs_shap: number;
    relative_importance_pct: number;
  }>;
}

export interface MoilMinePoint {
  mine_id: string;
  name: string;
  code: string;
  district: string;
  state: string;
  latitude: number;
  longitude: number;
}
