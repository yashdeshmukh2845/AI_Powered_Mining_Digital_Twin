export interface IndiaMineItem {
  mine_id: string;
  name: string;
  company: string;
  state: string;
  district: string;
  lat: number;
  lon: number;
  status: string;
  belt_region_id: string;
  lease_radius_km: number;
  source: string;
  verified: boolean;
  assay_count: number;
  grade_method: 'ordinary_kriging' | 'quantile_gbm' | 'none';
  grade_status: string;
  mined_points_count: number;
  data_source: 'public_real' | 'uploaded' | 'synthetic';
  lease_geojson: any;
}

export interface NationalGridPoint {
  cell_id: string;
  region_id: string;
  lat: number;
  lon: number;
  priority_score: number;
  data_source: string;
  low_confidence_cover: boolean;
}

export interface NationalRegionMeta {
  region_id: string;
  name: string;
  bbox: [number, number, number, number];
  is_built: boolean;
  heatmap_url: string;
}

export interface CandidatePoint {
  rank: number;
  cell_id: string;
  lat: number;
  lon: number;
  priority_score: number;
  priority_percentile: number;
  estimated_mn_pct: number | null;
  estimated_fe_pct?: number | null;
  estimated_sio2_pct?: number | null;
  p10: number | null;
  p90: number | null;
  grade_available: boolean;
  grade_status: string;
  grade_model_method: 'ordinary_kriging' | 'quantile_gbm' | 'none';
  grade_data_source: string | null;
  composite_rank_score: number;
  low_confidence_cover: boolean;
  shap_drivers: string[];
  distance_from_last_mined_m: number | null;
  label_text: string;
  data_source: 'public_real' | 'uploaded' | 'synthetic';
  model_version: string;
}

export interface MinedTimelineEntry {
  order: number;
  log_id: string;
  cell_id: string;
  lat: number;
  lon: number;
  status: string;
  predicted_score: number;
  predicted_mn_pct: number | null;
  p10: number | null;
  p90: number | null;
  actual_mn_pct: number | null;
  tonnes_extracted: number | null;
  mined_date: string | null;
  operator: string | null;
  notes: string | null;
  data_source: string;
  model_version: string | null;
}

export interface MineCandidatesResponse {
  mine: IndiaMineItem;
  weights: {
    w_priority: number;
    w_grade: number;
    w_certainty: number;
    min_spacing_m: number;
  };
  data_source: 'public_real' | 'uploaded' | 'synthetic';
  grade_available: boolean;
  grade_status: string;
  grade_model_method: string;
  n_assays: number;
  grade_validation: any;
  next_best_point: CandidatePoint | null;
  next_point_rationale: string;
  top_alternatives: CandidatePoint[];
  candidates: CandidatePoint[];
  mined_timeline: MinedTimelineEntry[];
  assays: Array<{
    id: string;
    name: string;
    lat: number;
    lon: number;
    mn_pct: number;
    fe_pct?: number | null;
    sio2_pct?: number | null;
    depth?: number | null;
    data_source: string;
  }>;
  disclaimer: string;
}

export interface MiningLogResponse {
  mine_id: string;
  count: number;
  mae_actual_vs_predicted: number | null;
  log: MinedTimelineEntry[];
  predicted_vs_actual: Array<{
    label: string;
    predicted: number;
    actual: number;
    p10: number | null;
    p90: number | null;
    abs_error: number;
  }>;
  disclaimer: string;
}

export interface TrainStreamPoint {
  tree_count: number;
  total_trees: number;
  train_logloss: number;
  val_logloss: number;
  val_auc: number;
  elapsed_ms: number;
  n_train: number;
  n_val: number;
  done: boolean;
}
