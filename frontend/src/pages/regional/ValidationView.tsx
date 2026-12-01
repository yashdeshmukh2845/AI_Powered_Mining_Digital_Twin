import React from 'react';
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend,
  BarChart, Bar
} from 'recharts';
import { Award, ShieldAlert, TrendingUp } from 'lucide-react';
import type { RegionalValidationResponse } from '../../types/regional';

interface ValidationViewProps {
  validation: RegionalValidationResponse;
}

export const ValidationView: React.FC<ValidationViewProps> = ({ validation }) => {
  const blockSummary = validation.spatial_block_cv.summary;
  const xgbBlock = blockSummary.xgboost;
  const rfBlock = blockSummary.random_forest;
  const lrBlock = blockSummary.logistic_regression;
  const distBlock = blockSummary.distance_baseline;

  // Build Gain / Prediction-Area Chart series
  const paData = (xgbBlock?.mean_pa_curve || []).map((pt, idx) => ({
    area_pct: `${pt.area_pct}%`,
    area_num: pt.area_pct,
    XGBoost: pt.capture_pct,
    RandomForest: rfBlock?.mean_pa_curve?.[idx]?.capture_pct ?? 0,
    LogisticReg: lrBlock?.mean_pa_curve?.[idx]?.capture_pct ?? 0,
    DistanceOnly: distBlock?.mean_pa_curve?.[idx]?.capture_pct ?? 0,
    RandomChance: pt.area_pct,
  }));

  // Build ROC Chart series
  const rocData = (xgbBlock?.mean_roc_fpr || []).map((fprVal, idx) => ({
    fpr: Number(fprVal.toFixed(2)),
    XGBoost: xgbBlock?.mean_roc_tpr?.[idx] ?? 0,
    RandomForest: rfBlock?.mean_roc_tpr?.[idx] ?? 0,
    LogisticReg: lrBlock?.mean_roc_tpr?.[idx] ?? 0,
    DistanceOnly: distBlock?.mean_roc_tpr?.[idx] ?? 0,
    Random: Number(fprVal.toFixed(2)),
  }));

  const featureImpData = validation.feature_importance.slice(0, 10).map((f) => ({
    name: f.display_name.length > 28 ? `${f.display_name.slice(0, 26)}…` : f.display_name,
    fullName: f.display_name,
    pct: f.relative_importance_pct,
  }));

  const modelsList = [
    { key: 'xgboost', label: 'XGBoost (Shallow Regularised — Primary)', data: xgbBlock, highlight: true },
    { key: 'random_forest', label: 'Random Forest (Balanced Baseline)', data: rfBlock, highlight: false },
    { key: 'logistic_regression', label: 'Logistic Regression (Linear Baseline)', data: lrBlock, highlight: false },
    { key: 'distance_baseline', label: 'Distance-Only Baseline (Train Deposits)', data: distBlock, highlight: false },
  ];

  return (
    <div className="space-y-6">
      {/* Spatial CV Protocol & Geology Lift KPIs */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
          <span className="text-[11px] uppercase tracking-wider text-slate-400">Spatial Block CV AUC-ROC</span>
          <div className="text-2xl font-bold text-amber-400 mt-1">
            {(xgbBlock?.mean_auc_roc ?? 0).toFixed(3)}
          </div>
          <span className="text-[11px] text-slate-400">
            50 km blocks &ge; {validation.spatial_cv_rules.buffer_km} km train/test buffer
          </span>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
          <span className="text-[11px] uppercase tracking-wider text-slate-400">Distance-Only Baseline AUC</span>
          <div className="text-2xl font-bold text-slate-200 mt-1">
            {(distBlock?.mean_auc_roc ?? 0).toFixed(3)}
          </div>
          <span className="text-[11px] text-emerald-400 font-semibold">
            Geology Lift: {validation.distance_baseline_comparison.geology_auc_lift >= 0 ? '+' : ''}
            {validation.distance_baseline_comparison.geology_auc_lift.toFixed(3)} AUC
          </span>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
          <span className="text-[11px] uppercase tracking-wider text-slate-400">Top-10% Area Capture</span>
          <div className="text-2xl font-bold text-emerald-400 mt-1">
            {(xgbBlock?.mean_capture_top_10pct ?? 0).toFixed(1)}%
          </div>
          <span className="text-[11px] text-slate-400">
            vs {(distBlock?.mean_capture_top_10pct ?? 0).toFixed(1)}% distance-only baseline
          </span>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
          <span className="text-[11px] uppercase tracking-wider text-slate-400">Calibration (Brier Score)</span>
          <div className="text-2xl font-bold text-cyan-400 mt-1">
            {(xgbBlock?.mean_brier_score ?? 0).toFixed(3)}
          </div>
          <span className="text-[11px] text-slate-400">
            Averaged across {validation.spatial_cv_rules.n_pseudo_absence_draws} pseudo-absence draws
          </span>
        </div>
      </div>

      {/* Model Benchmark Table (Spatial Block CV) */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-2 mb-4">
          <div>
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Award className="w-4 h-4 text-amber-500" />
              Spatial Block CV Model Comparison ({validation.spatial_cv_rules.block_size_km} km Blocks, {validation.spatial_cv_rules.buffer_km} km Buffer)
            </h3>
            <p className="text-xs text-slate-400 mt-0.5">
              {validation.distance_baseline_comparison.note}
            </p>
          </div>
          <span className="text-[11px] font-mono bg-slate-950 border border-slate-800 px-2.5 py-1 rounded text-slate-300">
            Exclusion radius: {validation.spatial_cv_rules.pseudo_absence_exclusion_radius_km} km
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left text-slate-300">
            <thead className="text-[11px] uppercase bg-slate-950 text-slate-400 border-b border-slate-800">
              <tr>
                <th className="py-2.5 px-3">Model Family</th>
                <th className="py-2.5 px-3">AUC-ROC</th>
                <th className="py-2.5 px-3">PR-AUC</th>
                <th className="py-2.5 px-3">Brier Score</th>
                <th className="py-2.5 px-3">Top 5% Area</th>
                <th className="py-2.5 px-3">Top 10% Area</th>
                <th className="py-2.5 px-3">Top 20% Area</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {modelsList.map((m) => (
                <tr key={m.key} className={m.highlight ? 'bg-amber-500/10 font-semibold text-white' : ''}>
                  <td className="py-2.5 px-3">{m.label}</td>
                  <td className="py-2.5 px-3 font-mono">{m.data?.mean_auc_roc?.toFixed(3) ?? '-'}</td>
                  <td className="py-2.5 px-3 font-mono">{m.data?.mean_pr_auc?.toFixed(3) ?? '-'}</td>
                  <td className="py-2.5 px-3 font-mono">{m.data?.mean_brier_score?.toFixed(3) ?? '-'}</td>
                  <td className="py-2.5 px-3 font-mono">{m.data?.mean_capture_top_5pct?.toFixed(1) ?? '-'}%</td>
                  <td className="py-2.5 px-3 font-mono text-emerald-400">{m.data?.mean_capture_top_10pct?.toFixed(1) ?? '-'}%</td>
                  <td className="py-2.5 px-3 font-mono">{m.data?.mean_capture_top_20pct?.toFixed(1) ?? '-'}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Leave-One-Region-Out (LORO) Transfer Table */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
        <div className="mb-3">
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 text-cyan-400" />
            Leave-One-Region-Out (LORO) Belt Transfer Matrix
          </h3>
          <p className="text-xs text-amber-300/90 mt-1">
            {validation.spatial_cv_rules.loro_note}
          </p>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left text-slate-300">
            <thead className="text-[11px] uppercase bg-slate-950 text-slate-400 border-b border-slate-800">
              <tr>
                <th className="py-2.5 px-3">Held-Out Test Sub-Region</th>
                <th className="py-2.5 px-3">Validation Type</th>
                <th className="py-2.5 px-3">Min Separation</th>
                <th className="py-2.5 px-3">XGBoost AUC</th>
                <th className="py-2.5 px-3">LogReg AUC</th>
                <th className="py-2.5 px-3">Distance Baseline AUC</th>
                <th className="py-2.5 px-3">Top 10% Capture</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {validation.loro.folds.map((fold) => (
                <tr key={fold.fold_name}>
                  <td className="py-2.5 px-3 font-medium text-white">{fold.label}</td>
                  <td className="py-2.5 px-3">
                    <span
                      className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase ${
                        fold.belt_relationship === 'cross_belt_transfer'
                          ? 'bg-cyan-950 text-cyan-300 border border-cyan-700'
                          : 'bg-slate-800 text-slate-300'
                      }`}
                    >
                      {fold.belt_relationship === 'cross_belt_transfer' ? 'Cross-Belt Transfer' : 'Within Sausar Belt'}
                    </span>
                  </td>
                  <td className="py-2.5 px-3 font-mono text-emerald-400">
                    {fold.min_train_test_separation_km.toFixed(1)} km
                  </td>
                  <td className="py-2.5 px-3 font-mono text-amber-400 font-bold">
                    {fold.models.xgboost.auc_roc.toFixed(3)}
                  </td>
                  <td className="py-2.5 px-3 font-mono">
                    {fold.models.logistic_regression.auc_roc.toFixed(3)}
                  </td>
                  <td className="py-2.5 px-3 font-mono text-rose-400">
                    {fold.models.distance_baseline.auc_roc.toFixed(3)}
                  </td>
                  <td className="py-2.5 px-3 font-mono">
                    {fold.models.xgboost.capture_top_10pct.toFixed(1)}%
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Charts: Prediction-Area (Gain) Curve & ROC Curve */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
          <h3 className="text-sm font-bold text-white mb-1 flex items-center gap-2">
            <TrendingUp className="w-4 h-4 text-emerald-400" />
            Prediction-Area (Gain) Curve
          </h3>
          <p className="text-xs text-slate-400 mb-4">
            Percentage of held-out deposits captured vs. percentage of ranked regional area targeted.
          </p>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={paData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="area_pct" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} domain={[0, 100]} unit="%" />
                <Tooltip contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 12 }} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Line type="monotone" dataKey="XGBoost" stroke="#f59e0b" strokeWidth={2.5} dot={{ r: 3 }} />
                <Line type="monotone" dataKey="RandomForest" stroke="#10b981" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="LogisticReg" stroke="#38bdf8" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="DistanceOnly" stroke="#f43f5e" strokeDasharray="4 4" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="RandomChance" stroke="#64748b" strokeDasharray="2 4" strokeWidth={1.5} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
          <h3 className="text-sm font-bold text-white mb-1">Mean Spatial CV ROC Curve</h3>
          <p className="text-xs text-slate-400 mb-4">
            True Positive Rate vs False Positive Rate averaged over buffered 50 km block folds.
          </p>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={rocData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="fpr" stroke="#94a3b8" fontSize={11} type="number" domain={[0, 1]} />
                <YAxis stroke="#94a3b8" fontSize={11} domain={[0, 1]} />
                <Tooltip contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 12 }} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Line type="monotone" dataKey="XGBoost" stroke="#f59e0b" strokeWidth={2.5} dot={false} />
                <Line type="monotone" dataKey="RandomForest" stroke="#10b981" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="LogisticReg" stroke="#38bdf8" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="DistanceOnly" stroke="#f43f5e" strokeDasharray="4 4" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="Random" stroke="#64748b" strokeDasharray="2 4" strokeWidth={1} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Global SHAP Feature Importance */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
        <h3 className="text-sm font-bold text-white mb-1">
          Global Feature Importance (Relative Mean |TreeSHAP|)
        </h3>
        <p className="text-xs text-slate-400 mb-4">
          Note: Known deposit proximity (dist_nearest_known_deposit_km) is strictly excluded from model features.
        </p>
        <div className="h-72">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={featureImpData} layout="vertical" margin={{ left: 40, right: 20 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis type="number" stroke="#94a3b8" fontSize={11} unit="%" />
              <YAxis type="category" dataKey="name" stroke="#cbd5e1" fontSize={11} width={190} />
              <Tooltip
                contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 12 }}
                formatter={(v: any) => [`${v}%`, 'Relative SHAP Share']}
              />
              <Bar dataKey="pct" fill="#f59e0b" radius={[0, 4, 4, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
};
