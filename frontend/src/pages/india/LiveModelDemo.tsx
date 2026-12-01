import React, { useEffect, useRef, useState } from 'react';
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend,
  BarChart, Bar
} from 'recharts';
import {
  Activity, Cpu, FileCheck2, Play, Radar, ShieldCheck, Sliders, Upload
} from 'lucide-react';
import { api } from '../../services/api';
import type { TrainStreamPoint } from '../../types/india';

export const LiveModelDemo: React.FC = () => {
  const [regionId, setRegionId] = useState<string>('maha_mp_odisha');
  const [transparency, setTransparency] = useState<any>(null);

  // 1. Real SSE Training Stream state
  const [isTraining, setIsTraining] = useState<boolean>(false);
  const [trainPoints, setTrainPoints] = useState<TrainStreamPoint[]>([]);
  const eventSourceRef = useRef<EventSource | null>(null);

  // 2. Real Predict Scan state
  const [isScanning, setIsScanning] = useState<boolean>(false);
  const [scanResult, setScanResult] = useState<any>(null);

  // 3. What-If live sliders
  const [whatIfParams, setWhatIfParams] = useState({
    dist_favourable_unit_km: 1.0,
    dist_nearest_lineament_km: 1.5,
    gravity_bouguer_mgal: 8.0,
    magnetic_anomaly_nT: 45.0,
    ndvi: 0.25,
  });
  const [whatIfResult, setWhatIfResult] = useState<any>(null);

  // 4. Evaluator CSV upload scoring
  const [evalCsvResult, setEvalCsvResult] = useState<any>(null);
  const [evalError, setEvalError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getDemoTransparency(regionId)
      .then((res) => setTransparency(res))
      .catch(() => setTransparency(null));
  }, [regionId]);

  useEffect(() => {
    const t = setTimeout(() => {
      api
        .runDemoWhatIf({ region_id: regionId, ...whatIfParams })
        .then((res) => setWhatIfResult(res))
        .catch(() => {});
    }, 120);
    return () => clearTimeout(t);
  }, [regionId, whatIfParams]);

  useEffect(() => {
    return () => {
      if (eventSourceRef.current) eventSourceRef.current.close();
    };
  }, []);

  const startRealTraining = () => {
    if (eventSourceRef.current) eventSourceRef.current.close();
    setTrainPoints([]);
    setIsTraining(true);

    const es = new EventSource(api.getDemoTrainStreamUrl(regionId));
    eventSourceRef.current = es;

    es.onmessage = (evt) => {
      try {
        const pt: TrainStreamPoint = JSON.parse(evt.data);
        setTrainPoints((prev) => [...prev, pt]);
        if (pt.done) {
          setIsTraining(false);
          es.close();
        }
      } catch {
        // ignore malformed packet
      }
    };
    es.onerror = () => {
      setIsTraining(false);
      es.close();
    };
  };

  const runLivePredictScan = async () => {
    setIsScanning(true);
    setScanResult(null);
    try {
      const res = await api.runDemoPredictScan(regionId, 25000);
      setScanResult(res);
    } finally {
      // Terminates immediately when the real inference HTTP response returns (zero artificial sleeps)
      setIsScanning(false);
    }
  };

  const handleEvalCsvUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setEvalError(null);
    const fd = new FormData();
    fd.append('file', f);
    fd.append('region_id', regionId);
    try {
      const res = await api.scoreDemoCsv(fd);
      setEvalCsvResult(res);
    } catch (err: any) {
      setEvalError(err.message || 'CSV scoring failed');
    }
  };

  const meta = transparency?.artifact_metadata;
  const val = transparency?.validation;
  const latestTrain = trainPoints.length > 0 ? trainPoints[trainPoints.length - 1] : null;
  const blockSum = val?.spatial_block_cv?.summary;

  return (
    <div className="space-y-6 pb-12">
      {/* Header & Belt Selector */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-bold text-white flex items-center gap-2">
            <Cpu className="w-5 h-5 text-amber-500" />
            Live Model Demo &mdash; Prove the ML
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Real incremental XGBoost training over SSE, live timed cell inference, interactive TreeSHAP What-If scoring, and artifact SHA-256 verification.
          </p>
        </div>

        <select
          value={regionId}
          onChange={(e) => setRegionId(e.target.value)}
          className="bg-slate-950 border border-slate-700 text-xs text-slate-200 rounded-lg px-3 py-2 focus:outline-none focus:border-amber-500"
        >
          <option value="maha_mp_odisha">MH-MP-Odisha Belt</option>
          <option value="karnataka">Karnataka Belt</option>
          <option value="andhra_telangana">Andhra &amp; Telangana Belt</option>
          <option value="jharkhand">Jharkhand Belt</option>
          <option value="rajasthan_gujarat">Rajasthan &amp; Gujarat Belt</option>
        </select>
      </div>

      {/* Row 1: Real Streaming Training + Timed Prediction Scan */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-7 bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-white flex items-center gap-2">
                <Activity className="w-4 h-4 text-emerald-400" />
                1. Real Streaming XGBoost Training (SSE)
              </h3>
              <p className="text-xs text-slate-400">
                Streams genuine `xgb.train` rounds on spatial West-vs-East folds (zero simulated sleeps).
              </p>
            </div>
            <button
              onClick={startRealTraining}
              disabled={isTraining}
              className="px-3.5 py-2 bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-slate-950 font-bold text-xs rounded-lg flex items-center gap-1.5"
            >
              <Play className="w-3.5 h-3.5" />
              {isTraining ? 'Training Real Trees...' : 'Run Real Training'}
            </button>
          </div>

          {latestTrain && (
            <div className="grid grid-cols-4 gap-2 text-xs">
              <div className="bg-slate-950 p-2.5 rounded border border-slate-800">
                <span className="text-[10px] text-slate-400 block">Trees Built</span>
                <span className="font-mono font-bold text-white">
                  {latestTrain.tree_count} / {latestTrain.total_trees}
                </span>
              </div>
              <div className="bg-slate-950 p-2.5 rounded border border-slate-800">
                <span className="text-[10px] text-slate-400 block">Val Logloss</span>
                <span className="font-mono font-bold text-amber-400">{latestTrain.val_logloss.toFixed(4)}</span>
              </div>
              <div className="bg-slate-950 p-2.5 rounded border border-slate-800">
                <span className="text-[10px] text-slate-400 block">Spatial Val AUC</span>
                <span className="font-mono font-bold text-emerald-400">{latestTrain.val_auc.toFixed(4)}</span>
              </div>
              <div className="bg-slate-950 p-2.5 rounded border border-slate-800">
                <span className="text-[10px] text-slate-400 block">Elapsed Real Time</span>
                <span className="font-mono font-bold text-cyan-400">{latestTrain.elapsed_ms.toFixed(0)} ms</span>
              </div>
            </div>
          )}

          <div className="h-56 bg-slate-950 rounded-lg border border-slate-800 p-2">
            {trainPoints.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={trainPoints}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="tree_count" stroke="#94a3b8" fontSize={10} />
                  <YAxis stroke="#94a3b8" fontSize={10} />
                  <Tooltip contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 11 }} />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Line type="monotone" dataKey="train_logloss" name="Train Logloss" stroke="#38bdf8" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="val_logloss" name="Spatial Val Logloss" stroke="#f59e0b" strokeWidth={2} dot={{ r: 2 }} />
                </LineChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full flex items-center justify-center text-xs text-slate-500">
                Click "Run Real Training" to watch live gradient-boosting rounds stream from Python.
              </div>
            )}
          </div>
        </div>

        {/* 2. Real Predict Scan + Transparency Artifact Card */}
        <div className="lg:col-span-5 space-y-4">
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-bold text-white flex items-center gap-2">
                  <Radar className={`w-4 h-4 text-cyan-400 ${isScanning ? 'animate-spin' : ''}`} />
                  2. Timed Ensemble Inference Scan
                </h3>
                <p className="text-xs text-slate-400">Scan animation runs strictly during actual model execution.</p>
              </div>
              <button
                onClick={runLivePredictScan}
                disabled={isScanning}
                className="px-3 py-2 bg-cyan-500 hover:bg-cyan-400 disabled:opacity-50 text-slate-950 font-bold text-xs rounded-lg"
              >
                {isScanning ? 'Scoring...' : 'Predict 25k Cells'}
              </button>
            </div>

            {isScanning && (
              <div className="w-full h-2 bg-slate-800 rounded-full overflow-hidden">
                <div className="h-full bg-cyan-400 animate-pulse w-full" />
              </div>
            )}

            {scanResult && (
              <div className="grid grid-cols-3 gap-2 text-xs pt-1">
                <div className="bg-slate-950 p-2.5 rounded border border-slate-800">
                  <span className="text-[10px] text-slate-400 block">Latency (Measured)</span>
                  <span className="font-mono font-bold text-emerald-400">{scanResult.latency_ms} ms</span>
                </div>
                <div className="bg-slate-950 p-2.5 rounded border border-slate-800">
                  <span className="text-[10px] text-slate-400 block">Cells Scored</span>
                  <span className="font-mono font-bold text-white">{scanResult.cells_scored.toLocaleString()}</span>
                </div>
                <div className="bg-slate-950 p-2.5 rounded border border-slate-800">
                  <span className="text-[10px] text-slate-400 block">P90 Score</span>
                  <span className="font-mono font-bold text-amber-400">{scanResult.p90_priority_score}/100</span>
                </div>
              </div>
            )}
          </div>

          {/* Model Is Real Card (Artifact SHA-256 + Metadata) */}
          {meta && (
            <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 text-xs space-y-2">
              <h3 className="text-sm font-bold text-white flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-emerald-400" />
                Model Artifact Integrity ("Model Is Real")
              </h3>
              <div className="bg-slate-950 border border-slate-800 rounded-lg p-3 space-y-1.5 font-mono text-[11px]">
                <div className="flex justify-between">
                  <span className="text-slate-400">Version:</span>
                  <span className="text-amber-300">{meta.model_version}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Trained UTC:</span>
                  <span className="text-slate-200">{meta.trained_at}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Samples / Draws:</span>
                  <span className="text-slate-200">
                    {meta.n_positives} pos / {meta.n_negatives_per_draw} neg &times; {meta.n_draws} draws
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Artifact Size:</span>
                  <span className="text-slate-200">{meta.artifact_size_kb} KB</span>
                </div>
                <div>
                  <span className="text-slate-400 block">SHA-256 Hash:</span>
                  <span className="text-emerald-400 break-all text-[10px]">{meta.artifact_sha256}</span>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Row 2: Live What-If Sliders + Evaluator CSV Test */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-6 bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4 text-xs">
          <div className="flex justify-between items-center">
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Sliders className="w-4 h-4 text-amber-400" />
              3. Live What-If Probe (Real XGBoost + TreeSHAP)
            </h3>
            {whatIfResult && (
              <span className="px-3 py-1 bg-amber-500/20 border border-amber-500 text-amber-300 font-mono font-bold rounded-full">
                Priority Score: {whatIfResult.priority_score_100}/100 ({whatIfResult.latency_ms} ms)
              </span>
            )}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {[
              { key: 'dist_favourable_unit_km', label: 'Dist. Favourable Unit (km)', min: 0, max: 40, step: 0.5 },
              { key: 'dist_nearest_lineament_km', label: 'Dist. Fault / Lineament (km)', min: 0, max: 40, step: 0.5 },
              { key: 'gravity_bouguer_mgal', label: 'Bouguer Gravity (mGal)', min: -40, max: 40, step: 1 },
              { key: 'magnetic_anomaly_nT', label: 'Magnetic Anomaly (nT)', min: -150, max: 250, step: 5 },
              { key: 'ndvi', label: 'Surface Cover NDVI (>0.45 low conf)', min: 0.05, max: 0.85, step: 0.02 },
            ].map((s) => (
              <label key={s.key} className="bg-slate-950 p-2.5 rounded border border-slate-800 block">
                <div className="flex justify-between text-slate-300 mb-1">
                  <span>{s.label}</span>
                  <span className="font-mono text-amber-400 font-bold">
                    {(whatIfParams as any)[s.key]}
                  </span>
                </div>
                <input
                  type="range"
                  min={s.min}
                  max={s.max}
                  step={s.step}
                  value={(whatIfParams as any)[s.key]}
                  onChange={(e) =>
                    setWhatIfParams((p) => ({ ...p, [s.key]: parseFloat(e.target.value) }))
                  }
                  className="w-full accent-amber-500"
                />
              </label>
            ))}
          </div>

          {whatIfResult?.shap_contributions && (
            <div className="space-y-1.5 pt-2">
              <strong className="text-slate-400 uppercase text-[10px]">
                Live TreeSHAP Drivers (Direction &amp; Relative Share):
              </strong>
              {whatIfResult.shap_contributions.slice(0, 5).map((c: any) => (
                <div key={c.feature} className="flex items-center justify-between bg-slate-950 px-2.5 py-1.5 rounded border border-slate-800">
                  <span className="text-slate-300 truncate pr-2">{c.narrative}</span>
                  <span
                    className={`font-mono font-bold shrink-0 ${
                      c.direction === 'increases_priority' ? 'text-emerald-400' : 'text-rose-400'
                    }`}
                  >
                    {c.direction === 'increases_priority' ? '+' : '-'}{c.relative_magnitude_pct}%
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* 4. Evaluator Upload Scoring Test + Spatial CV Summary */}
        <div className="lg:col-span-6 space-y-4">
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3 text-xs">
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Upload className="w-4 h-4 text-cyan-400" />
              4. Evaluator Live CSV Scoring Test
            </h3>
            <p className="text-slate-400">
              Upload any CSV containing India `lat, lon` coordinates to score it live without modifying database state.
            </p>
            <label className="flex items-center justify-center gap-2 border-2 border-dashed border-slate-700 hover:border-cyan-500 rounded-xl p-4 cursor-pointer bg-slate-950 text-slate-300">
              <FileCheck2 className="w-4 h-4 text-cyan-400" />
              <span>Upload CSV / XLSX to score live against `{regionId}`</span>
              <input type="file" accept=".csv,.xlsx" onChange={handleEvalCsvUpload} className="hidden" />
            </label>

            {evalError && <div className="text-rose-400 text-xs">{evalError}</div>}

            {evalCsvResult && (
              <div className="space-y-2">
                <div className="flex justify-between text-emerald-400 font-semibold">
                  <span>Scored {evalCsvResult.scored_count} points in {evalCsvResult.latency_ms} ms</span>
                  <span>Rejected: {evalCsvResult.rejected_count}</span>
                </div>
                <div className="max-h-40 overflow-y-auto border border-slate-800 rounded">
                  <table className="w-full text-[11px] text-left text-slate-300">
                    <thead className="bg-slate-950 text-slate-400 sticky top-0">
                      <tr>
                        <th className="p-2">Name</th>
                        <th className="p-2">Score (/100)</th>
                        <th className="p-2">Percentile</th>
                        <th className="p-2">Cover Flag</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800">
                      {evalCsvResult.rows.slice(0, 25).map((r: any, idx: number) => (
                        <tr key={idx}>
                          <td className="p-2">{r.name}</td>
                          <td className="p-2 font-mono text-amber-400 font-bold">{r.priority_score}</td>
                          <td className="p-2 font-mono">{r.priority_percentile}%</td>
                          <td className="p-2">{r.low_confidence_cover ? 'Dense Cover' : 'Exposed'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>

          {/* 5. Saved Spatial CV & Distance Baseline Comparison */}
          {blockSum && (
            <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 text-xs space-y-2">
              <h3 className="text-sm font-bold text-white">5. Saved Spatial CV vs. Distance-Only Baseline</h3>
              <div className="h-44">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={[
                      { name: 'XGBoost', auc: blockSum.xgboost?.mean_auc_roc ?? 0 },
                      { name: 'Random Forest', auc: blockSum.random_forest?.mean_auc_roc ?? 0 },
                      { name: 'LogReg Baseline', auc: blockSum.logistic_regression?.mean_auc_roc ?? 0 },
                      { name: 'Distance-Only', auc: blockSum.distance_baseline?.mean_auc_roc ?? 0 },
                    ]}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="name" stroke="#94a3b8" fontSize={10} />
                    <YAxis stroke="#94a3b8" fontSize={10} domain={[0, 1]} />
                    <Tooltip contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 11 }} />
                    <Bar dataKey="auc" name="Spatial Block AUC-ROC" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
