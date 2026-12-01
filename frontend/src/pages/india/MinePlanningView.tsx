import React, { useEffect, useState } from 'react';
import {
  MapContainer,
  TileLayer,
  CircleMarker,
  GeoJSON,
  Polyline,
  Tooltip,
  useMap,
} from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import {
  ResponsiveContainer, ComposedChart, Line, Scatter, XAxis, YAxis, CartesianGrid, Tooltip as RTooltip, Legend
} from 'recharts';
import {
  ArrowLeft, CheckSquare, ChevronDown, Crosshair, Download, Layers, Pickaxe, Sliders, Upload, AlertTriangle
} from 'lucide-react';
import { api } from '../../services/api';
import type { CandidatePoint, IndiaMineItem, MineCandidatesResponse, MiningLogResponse } from '../../types/india';

interface MinePlanningViewProps {
  mine: IndiaMineItem;
  onBack: () => void;
  onOpenImport: () => void;
  refreshTrigger: number;
}

const FlyToController: React.FC<{ lat: number; lon: number; zoom: number; flyKey: number }> = ({
  lat,
  lon,
  zoom,
  flyKey,
}) => {
  const map = useMap();
  useEffect(() => {
    map.flyTo([lat, lon], zoom, { duration: 1.2 });
  }, [lat, lon, zoom, flyKey, map]);
  return null;
};

export const MinePlanningView: React.FC<MinePlanningViewProps> = ({
  mine,
  onBack,
  onOpenImport,
  refreshTrigger,
}) => {
  const [weights, setWeights] = useState({
    w_priority: 0.50,
    w_grade: 0.35,
    w_certainty: 0.15,
    min_spacing_m: 150,
  });

  const [data, setData] = useState<MineCandidatesResponse | null>(null);
  const [focusedCandidate, setFocusedCandidate] = useState<CandidatePoint | null>(null);
  const [logData, setLogData] = useState<MiningLogResponse | null>(null);
  const [layers, setLayers] = useState<any>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [flyTarget, setFlyTarget] = useState<{ lat: number; lon: number; zoom: number; key: number }>({
    lat: mine.lat,
    lon: mine.lon,
    zoom: 13,
    key: 1,
  });

  // Layer toggles
  const [showCandidates, setShowCandidates] = useState<boolean>(true);
  const [showMined, setShowMined] = useState<boolean>(true);
  const [showAssays, setShowAssays] = useState<boolean>(true);
  const [showLineaments, setShowLineaments] = useState<boolean>(true);
  const [showLease, setShowLease] = useState<boolean>(true);

  // Mark Mined modal state
  const [markTarget, setMarkTarget] = useState<CandidatePoint | null>(null);
  const [actualMnInput, setActualMnInput] = useState<string>('');
  const [tonnesInput, setTonnesInput] = useState<string>('1200');
  const [operatorInput, setOperatorInput] = useState<string>('Yash Deshmukh');
  const [notesInput, setNotesInput] = useState<string>('');
  const [submittingMined, setSubmittingMined] = useState<boolean>(false);

  const loadMineBundle = async () => {
    setLoading(true);
    setError(null);
    try {
      const [candRes, logRes, layRes] = await Promise.all([
        api.getIndiaMineCandidates(mine.mine_id, weights),
        api.getIndiaMiningLog(mine.mine_id),
        api.getIndiaMineLayers(mine.mine_id),
      ]);
      setData(candRes);
      setFocusedCandidate(candRes.next_best_point);
      setLogData(logRes);
      setLayers(layRes);
    } catch (err: any) {
      setError(err.message || 'Failed to load mine candidates');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setFlyTarget({ lat: mine.lat, lon: mine.lon, zoom: 13, key: Date.now() });
    loadMineBundle();
  }, [mine.mine_id, weights.w_priority, weights.w_grade, weights.w_certainty, weights.min_spacing_m, refreshTrigger]);

  const handleShowNextPoint = () => {
    if (!data?.next_best_point) return;
    setFocusedCandidate(data.next_best_point);
    setFlyTarget({
      lat: data.next_best_point.lat,
      lon: data.next_best_point.lon,
      zoom: 14,
      key: Date.now(),
    });
  };

  const handleConfirmMarkMined = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!markTarget) return;
    setSubmittingMined(true);
    try {
      const res = await api.markPointMined(mine.mine_id, {
        cell_id: markTarget.cell_id,
        lat: markTarget.lat,
        lon: markTarget.lon,
        predicted_score: markTarget.priority_score,
        predicted_mn_pct: markTarget.estimated_mn_pct,
        p10: markTarget.p10,
        p90: markTarget.p90,
        actual_mn_pct: actualMnInput ? parseFloat(actualMnInput) : null,
        tonnes_extracted: tonnesInput ? parseFloat(tonnesInput) : null,
        operator: operatorInput,
        notes: notesInput,
        data_source: markTarget.data_source,
        model_version: markTarget.model_version,
        ...weights,
      });
      setData(res);
      setFocusedCandidate(res.next_best_point);
      const updatedLog = await api.getIndiaMiningLog(mine.mine_id);
      setLogData(updatedLog);
      setMarkTarget(null);
      setActualMnInput('');
      setNotesInput('');
      if (res.next_best_point) {
        setFlyTarget({
          lat: res.next_best_point.lat,
          lon: res.next_best_point.lon,
          zoom: 14,
          key: Date.now(),
        });
      }
    } catch (err: any) {
      setError(err.message || 'Failed to mark point mined');
    } finally {
      setSubmittingMined(false);
    }
  };

  const handleRestoreLogUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    const fd = new FormData();
    fd.append('file', f);
    try {
      await api.restoreMiningLog(mine.mine_id, fd);
      await loadMineBundle();
    } catch (err: any) {
      setError(err.message || 'Restore failed');
    }
  };

  const minedLinePositions: [number, number][] = (data?.mined_timeline || []).map((m) => [m.lat, m.lon]);

  return (
    <div className="space-y-4">
      {/* Header Bar */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button
            onClick={onBack}
            className="px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg text-xs font-semibold flex items-center gap-1.5"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            All India Map
          </button>
          <div>
            <h3 className="text-base font-bold text-white flex items-center gap-2">
              <Pickaxe className="w-4 h-4 text-amber-500" />
              {mine.name} ({mine.mine_id})
            </h3>
            <p className="text-[11px] text-slate-400">
              {mine.district}, {mine.state} &bull; {mine.company} &bull; Belt: <code>{mine.belt_region_id}</code>
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <button
            onClick={handleShowNextPoint}
            disabled={!data?.next_best_point}
            className="px-3 py-1.5 bg-amber-500 hover:bg-amber-400 disabled:opacity-50 text-slate-950 font-bold rounded-lg flex items-center gap-1.5"
          >
            <Crosshair className="w-3.5 h-3.5" />
            Show next point
          </button>
          <button
            onClick={onOpenImport}
            className="px-3 py-1.5 bg-cyan-900/60 hover:bg-cyan-800/80 border border-cyan-700 text-cyan-200 font-semibold rounded-lg flex items-center gap-1.5"
          >
            <Upload className="w-3.5 h-3.5" />
            Import CSV
          </button>
          <a
            href={api.getMiningLogExcelUrl(mine.mine_id)}
            download
            className="px-3 py-1.5 bg-emerald-900/50 hover:bg-emerald-800/70 border border-emerald-700 text-emerald-200 font-semibold rounded-lg flex items-center gap-1.5"
          >
            <Download className="w-3.5 h-3.5" />
            Excel Log (.xlsx)
          </a>
          <label className="px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-200 font-semibold rounded-lg cursor-pointer">
            Restore Log
            <input type="file" accept=".xlsx,.csv" onChange={handleRestoreLogUpload} className="hidden" />
          </label>
        </div>
      </div>

      {/* Synthetic Data Warning for Grades / Candidates */}
      {data?.data_source === 'synthetic' && (
        <div className="bg-amber-950/60 border border-amber-600/70 rounded-xl px-4 py-2.5 text-xs text-amber-200 flex items-center justify-between gap-2">
          <span className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
            <strong>Synthetic Demo Data Active:</strong> Grade figures (where shown) are labelled <em>demo values</em> and synthetic metrics are not scientific evidence.
          </span>
          <span className="font-mono text-[11px] text-amber-300">
            Method: {data.grade_model_method} ({data.n_assays} assays)
          </span>
        </div>
      )}

      {error && (
        <div className="bg-red-950/70 border border-red-700 rounded-xl p-3 text-xs text-red-200">{error}</div>
      )}

      {/* Map + Side Panel */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        <div className="lg:col-span-7 space-y-3">
          {/* Layer Toggles */}
          <div className="bg-slate-900 border border-slate-800 rounded-xl px-3.5 py-2.5 flex flex-wrap items-center gap-4 text-xs text-slate-300">
            <span className="font-semibold text-slate-400 flex items-center gap-1">
              <Layers className="w-3.5 h-3.5 text-amber-400" />
              Lease Layers:
            </span>
            {[
              { lbl: 'Candidates', val: showCandidates, set: setShowCandidates },
              { lbl: 'Mined Timeline', val: showMined, set: setShowMined },
              { lbl: `Assays (${data?.n_assays ?? 0})`, val: showAssays, set: setShowAssays },
              { lbl: 'Lineaments', val: showLineaments, set: setShowLineaments },
              { lbl: 'Lease Boundary', val: showLease, set: setShowLease },
            ].map((item) => (
              <label key={item.lbl} className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={item.val}
                  onChange={(e) => item.set(e.target.checked)}
                  className="accent-amber-500"
                />
                <span>{item.lbl}</span>
              </label>
            ))}
          </div>

          <div className="h-[520px] rounded-xl overflow-hidden border border-slate-800 bg-slate-950 relative">
            <MapContainer
              center={[mine.lat, mine.lon]}
              zoom={13}
              minZoom={9}
              maxZoom={17}
              style={{ height: '100%', width: '100%' }}
            >
              <TileLayer
                attribution="&copy; OpenStreetMap contributors"
                url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              />
              <FlyToController
                lat={flyTarget.lat}
                lon={flyTarget.lon}
                zoom={flyTarget.zoom}
                flyKey={flyTarget.key}
              />

              {showLease && layers?.lease && (
                <GeoJSON
                  key={`lease-${mine.mine_id}`}
                  data={layers.lease}
                  style={() => ({ color: '#f59e0b', weight: 2, dashArray: '6 4', fillOpacity: 0.05 })}
                />
              )}

              {showLineaments && layers?.lineaments?.features && (
                <GeoJSON
                  key={`lin-${mine.mine_id}`}
                  data={layers.lineaments}
                  style={() => ({ color: '#22d3ee', weight: 2, dashArray: '5 4', opacity: 0.75 })}
                />
              )}

              {/* Candidate Points */}
              {showCandidates &&
                (data?.candidates || []).map((c) => {
                  const isTop = data?.next_best_point?.cell_id === c.cell_id;
                  const isFocused = focusedCandidate?.cell_id === c.cell_id;
                  let fillColor: string;
                  if (isTop) {
                    fillColor = '#fde047';
                  } else if (c.grade_available && c.estimated_mn_pct !== null) {
                    const mn = c.estimated_mn_pct;
                    fillColor =
                      mn >= 35
                        ? '#a855f7'
                        : mn >= 25
                        ? '#f59e0b'
                        : mn >= 15
                        ? '#0ea5e9'
                        : '#64748b';
                  } else {
                    fillColor =
                      c.priority_score >= 70
                        ? '#f59e0b'
                        : c.priority_score >= 45
                        ? '#8d8672'
                        : '#334155';
                  }
                  return (
                    <CircleMarker
                      key={c.cell_id}
                      center={[c.lat, c.lon]}
                      radius={isTop ? 10 : isFocused ? 9 : Math.max(5, Math.min(8, c.priority_score / 12))}
                      eventHandlers={{
                        click: () => setFocusedCandidate(c),
                      }}
                      pathOptions={{
                        color: isTop || isFocused ? '#ffffff' : '#0f172a',
                        fillColor,
                        fillOpacity: 0.92,
                        weight: isTop ? 3 : isFocused ? 2.5 : 1,
                      }}
                    >
                      <Tooltip direction="top">
                        <div className="text-xs">
                          <strong>Rank #{c.rank} ({c.cell_id})</strong>
                          <br />
                          {c.label_text}
                          {(c.estimated_fe_pct !== null && c.estimated_fe_pct !== undefined) ||
                          (c.estimated_sio2_pct !== null && c.estimated_sio2_pct !== undefined) ? (
                            <>
                              <br />
                              <span className="text-[11px] text-slate-600">
                                Fe: {c.estimated_fe_pct ?? 'N/A'}% | SiO₂: {c.estimated_sio2_pct ?? 'N/A'}%
                              </span>
                            </>
                          ) : null}
                        </div>
                      </Tooltip>
                    </CircleMarker>
                  );
                })}

              {/* Assays / Boreholes */}
              {showAssays &&
                (data?.assays || []).map((a) => (
                  <CircleMarker
                    key={a.id}
                    center={[a.lat, a.lon]}
                    radius={4}
                    pathOptions={{ color: '#0f172a', fillColor: '#06b6d4', fillOpacity: 0.95, weight: 1 }}
                  >
                    <Tooltip>
                      <div className="text-xs">
                        <strong>{a.name}</strong> ({a.data_source})
                        <br />
                        Coords: {a.lat.toFixed(4)}, {a.lon.toFixed(4)}
                        <br />
                        Mn: {a.mn_pct.toFixed(1)}%
                        {a.fe_pct !== null && a.fe_pct !== undefined ? ` | Fe: ${a.fe_pct.toFixed(1)}%` : ''}
                        {a.sio2_pct !== null && a.sio2_pct !== undefined ? ` | SiO₂: ${a.sio2_pct.toFixed(1)}%` : ''}
                      </div>
                    </Tooltip>
                  </CircleMarker>
                ))}

              {/* Mined Timeline Path + Grey Markers */}
              {showMined && minedLinePositions.length > 1 && (
                <Polyline positions={minedLinePositions} pathOptions={{ color: '#94a3b8', weight: 2, dashArray: '4 4' }} />
              )}
              {showMined &&
                (data?.mined_timeline || []).map((m) => (
                  <CircleMarker
                    key={m.log_id}
                    center={[m.lat, m.lon]}
                    radius={8}
                    pathOptions={{ color: '#ffffff', fillColor: '#64748b', fillOpacity: 0.95, weight: 2 }}
                  >
                    <Tooltip permanent direction="center" className="font-bold text-[10px]">
                      #{m.order}
                    </Tooltip>
                  </CircleMarker>
                ))}
            </MapContainer>
          </div>
        </div>

        {/* Right Side Panel: Next Best Point, Weight Sliders, Ranked Candidates */}
        <div className="lg:col-span-5 space-y-3">
          {/* Next Best Point / Selected Candidate Card + Estimated Ore Assays & Quality */}
          {(() => {
            const activeCand = focusedCandidate || data?.next_best_point || null;
            const isRecommended =
              activeCand && data?.next_best_point && activeCand.cell_id === data.next_best_point.cell_id;
            return (
              <div className="bg-slate-900 border border-amber-500/50 rounded-xl p-4 space-y-3">
                <div className="flex justify-between items-center">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-amber-400">
                    {isRecommended ? 'Recommended Next Point' : `Selected Candidate (#${activeCand?.rank})`}
                  </span>
                  {activeCand && (
                    <button
                      onClick={() => setMarkTarget(activeCand)}
                      className="px-2.5 py-1 bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold text-xs rounded-md flex items-center gap-1"
                    >
                      <CheckSquare className="w-3.5 h-3.5" />
                      Mark as mined
                    </button>
                  )}
                </div>

                {loading ? (
                  <div className="text-xs text-slate-400 py-4">Scoring lease candidates...</div>
                ) : activeCand ? (
                  <>
                    <div className="flex items-baseline justify-between">
                      <span className="text-base font-bold text-white font-mono">{activeCand.cell_id}</span>
                      <span className="text-xs font-semibold text-emerald-400">{activeCand.label_text}</span>
                    </div>

                    {/* Estimated Ore Assays & Quality (matching Mine Map styling) */}
                    <div className="bg-slate-950 p-3 rounded-xl border border-slate-800 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="font-bold text-slate-300 text-[11px] uppercase tracking-wider">
                          Estimated Ore Assays &amp; Quality
                        </span>
                        {activeCand.grade_data_source === 'synthetic' && (
                          <span className="text-[10px] text-amber-400 font-semibold">Demo Values</span>
                        )}
                      </div>
                      <div className="grid grid-cols-3 gap-2 text-center">
                        <div className="p-2 rounded-lg bg-purple-950/50 border border-purple-800/40">
                          <p className="text-[10px] text-purple-300 font-semibold">Manganese</p>
                          <p className="text-base font-extrabold text-white font-mono mt-0.5">
                            {activeCand.estimated_mn_pct !== null ? `${activeCand.estimated_mn_pct.toFixed(2)}%` : 'N/A'}
                          </p>
                          <p className="text-[9px] text-purple-400">
                            {activeCand.p10 !== null && activeCand.p90 !== null
                              ? `P10–P90: ${activeCand.p10}–${activeCand.p90}%`
                              : 'Mn Grade'}
                          </p>
                        </div>

                        <div className="p-2 rounded-lg bg-blue-950/50 border border-blue-800/40">
                          <p className="text-[10px] text-blue-300 font-semibold">Iron (Fe)</p>
                          <p className="text-base font-extrabold text-white font-mono mt-0.5">
                            {activeCand.estimated_fe_pct !== null && activeCand.estimated_fe_pct !== undefined
                              ? `${activeCand.estimated_fe_pct.toFixed(2)}%`
                              : 'N/A'}
                          </p>
                          <p className="text-[9px] text-blue-400">Fe Grade</p>
                        </div>

                        <div className="p-2 rounded-lg bg-slate-800/60 border border-slate-700/40">
                          <p className="text-[10px] text-slate-400 font-semibold">Silica (SiO&#8322;)</p>
                          <p className="text-base font-extrabold text-white font-mono mt-0.5">
                            {activeCand.estimated_sio2_pct !== null && activeCand.estimated_sio2_pct !== undefined
                              ? `${activeCand.estimated_sio2_pct.toFixed(2)}%`
                              : 'N/A'}
                          </p>
                          <p className="text-[9px] text-slate-400">Insolubles</p>
                        </div>
                      </div>
                    </div>

                    <p className="text-xs text-slate-300 bg-slate-950 border border-slate-800 rounded-lg p-2.5 leading-relaxed">
                      {isRecommended
                        ? data?.next_point_rationale
                        : `Priority Score: ${activeCand.priority_score.toFixed(1)}/100 | ${activeCand.shap_drivers?.[0] || ''}`}
                    </p>
                  </>
                ) : (
                  <div className="text-xs text-slate-400">
                    No unmined candidates outside {weights.min_spacing_m} m buffer.
                  </div>
                )}
              </div>
            );
          })()}

          {/* Configurable Ranking Weights (collapsed by default to keep candidate list compact) */}
          <details className="group bg-slate-900 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs">
            <summary className="cursor-pointer list-none font-bold text-slate-300 flex items-center justify-between gap-2 select-none">
              <span className="flex items-center gap-1.5">
                <Sliders className="w-3.5 h-3.5 text-amber-400" />
                Weights &amp; Spacing ({weights.min_spacing_m} m)
              </span>
              <ChevronDown className="w-3.5 h-3.5 text-slate-400 transition-transform group-open:rotate-180" />
            </summary>
            <div className="grid grid-cols-2 gap-2.5 pt-2.5 mt-2 border-t border-slate-800">
              <label className="text-[11px] text-slate-400">
                Priority Weight ({weights.w_priority.toFixed(2)})
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={weights.w_priority}
                  onChange={(e) => setWeights((w) => ({ ...w, w_priority: parseFloat(e.target.value) }))}
                  className="w-full accent-amber-500"
                />
              </label>
              <label className="text-[11px] text-slate-400">
                Est. Mn% Weight ({weights.w_grade.toFixed(2)})
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={weights.w_grade}
                  onChange={(e) => setWeights((w) => ({ ...w, w_grade: parseFloat(e.target.value) }))}
                  className="w-full accent-amber-500"
                />
              </label>
              <label className="text-[11px] text-slate-400">
                Low-Uncertainty ({weights.w_certainty.toFixed(2)})
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={weights.w_certainty}
                  onChange={(e) => setWeights((w) => ({ ...w, w_certainty: parseFloat(e.target.value) }))}
                  className="w-full accent-amber-500"
                />
              </label>
              <label className="text-[11px] text-slate-400">
                Min Mined Spacing ({weights.min_spacing_m} m)
                <input
                  type="range"
                  min={150}
                  max={800}
                  step={50}
                  value={weights.min_spacing_m}
                  onChange={(e) => setWeights((w) => ({ ...w, min_spacing_m: parseInt(e.target.value, 10) }))}
                  className="w-full accent-amber-500"
                />
              </label>
            </div>
          </details>

          {/* Ranked Candidate List */}
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-3.5">
            <h4 className="text-xs font-bold text-white mb-2">
              Top Ranked Lease Candidates ({data?.candidates.length ?? 0} eligible)
            </h4>
            <div className="space-y-2 max-h-[250px] overflow-y-auto pr-1">
              {(data?.candidates || []).slice(0, 15).map((c) => (
                <div
                  key={c.cell_id}
                  onClick={() => {
                    setFocusedCandidate(c);
                    setFlyTarget({ lat: c.lat, lon: c.lon, zoom: 14, key: Date.now() });
                  }}
                  className={`bg-slate-950 border rounded-lg p-2.5 flex items-center justify-between gap-2 text-xs cursor-pointer transition ${
                    focusedCandidate?.cell_id === c.cell_id
                      ? 'border-amber-500/80'
                      : 'border-slate-800 hover:border-slate-600'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="font-bold text-slate-200 flex items-center gap-2">
                      <span className="text-amber-400">#{c.rank}</span>
                      <span className="font-mono">{c.cell_id}</span>
                    </div>
                    <div className="text-[11px] text-slate-400 truncate">{c.label_text}</div>
                  </div>
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      setMarkTarget(c);
                    }}
                    className="px-2.5 py-1 bg-slate-800 hover:bg-amber-500 hover:text-slate-950 text-slate-200 rounded text-[11px] font-semibold shrink-0 transition"
                  >
                    Mark mined
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Bottom Row: Grade LOOCV Summary & Predicted vs Actual Chart */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-5 bg-slate-900 border border-slate-800 rounded-xl p-4 text-xs space-y-2">
          <h4 className="font-bold text-white">Mine Grade Estimator &amp; LOOCV</h4>
          <p className="text-slate-400">
            Status: <strong className="text-slate-200">{data?.grade_status || 'Loading...'}</strong>
          </p>
          {data?.grade_validation?.loocv?.evaluated ? (
            <div className="grid grid-cols-2 gap-2 pt-1">
              <div className="bg-slate-950 p-2.5 rounded border border-slate-800">
                <span className="text-[10px] text-slate-400 block">LOOCV MAE (Mn %)</span>
                <span className="text-lg font-bold text-emerald-400">
                  {data.grade_validation.loocv.loocv_mae_mn_pct}%
                </span>
              </div>
              <div className="bg-slate-950 p-2.5 rounded border border-slate-800">
                <span className="text-[10px] text-slate-400 block">P10–P90 Coverage</span>
                <span className="text-lg font-bold text-cyan-400">
                  {data.grade_validation.loocv.p10_p90_coverage_pct}%
                </span>
              </div>
            </div>
          ) : (
            <p className="text-slate-400">Import at least 3 assays (or 5+ for LOOCV) to unlock grade estimates.</p>
          )}
        </div>

        <div className="lg:col-span-7 bg-slate-900 border border-slate-800 rounded-xl p-4 text-xs">
          <div className="flex justify-between items-center mb-2">
            <h4 className="font-bold text-white">Predicted vs. Actual Mn % on Mined Points</h4>
            {logData?.mae_actual_vs_predicted !== null && logData?.mae_actual_vs_predicted !== undefined && (
              <span className="font-mono text-emerald-400 font-bold">
                Mined MAE: {logData.mae_actual_vs_predicted}% Mn
              </span>
            )}
          </div>
          {logData?.predicted_vs_actual && logData.predicted_vs_actual.length > 0 ? (
            <div className="h-44">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={logData.predicted_vs_actual}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="label" stroke="#94a3b8" fontSize={10} />
                  <YAxis stroke="#94a3b8" fontSize={10} unit="%" />
                  <RTooltip contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 11 }} />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Line type="monotone" dataKey="predicted" name="Predicted Mn %" stroke="#f59e0b" strokeWidth={2} />
                  <Scatter dataKey="actual" name="Measured Actual Mn %" fill="#10b981" />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="text-slate-400 py-8 text-center">
              Mark points as mined and enter measured Mn % to track live Predicted vs. Actual accuracy here.
            </div>
          )}
        </div>
      </div>

      {/* Mark Mined Modal */}
      {markTarget && (
        <div className="fixed inset-0 z-[2000] bg-slate-950/80 flex items-center justify-center p-4">
          <form
            onSubmit={handleConfirmMarkMined}
            className="bg-slate-900 border border-slate-700 rounded-2xl w-full max-w-md p-5 space-y-4 text-xs text-slate-200"
          >
            <h4 className="text-sm font-bold text-white">
              Mark Point Mined: <span className="text-amber-400 font-mono">{markTarget.cell_id}</span>
            </h4>
            <p className="text-slate-400">
              Recording an actual measured Mn % registers it as a new <code>uploaded</code> assay, retrains the mine grade model, and selects the Next Best Point.
            </p>
            <div className="grid grid-cols-2 gap-3">
              <label className="block">
                <span className="text-slate-300 block mb-1">Actual Measured Mn % (optional)</span>
                <input
                  type="number"
                  step="0.1"
                  min="0"
                  max="75"
                  placeholder="e.g. 36.5"
                  value={actualMnInput}
                  onChange={(e) => setActualMnInput(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-700 rounded px-2.5 py-2 text-white"
                />
              </label>
              <label className="block">
                <span className="text-slate-300 block mb-1">Tonnes Extracted</span>
                <input
                  type="number"
                  step="10"
                  min="0"
                  value={tonnesInput}
                  onChange={(e) => setTonnesInput(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-700 rounded px-2.5 py-2 text-white"
                />
              </label>
            </div>
            <label className="block">
              <span className="text-slate-300 block mb-1">Operator</span>
              <input
                type="text"
                value={operatorInput}
                onChange={(e) => setOperatorInput(e.target.value)}
                className="w-full bg-slate-950 border border-slate-700 rounded px-2.5 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-slate-300 block mb-1">Shift Notes</span>
              <input
                type="text"
                placeholder="Face observation, bench level..."
                value={notesInput}
                onChange={(e) => setNotesInput(e.target.value)}
                className="w-full bg-slate-950 border border-slate-700 rounded px-2.5 py-2 text-white"
              />
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setMarkTarget(null)}
                className="px-3.5 py-2 bg-slate-800 hover:bg-slate-700 rounded-lg font-semibold"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submittingMined}
                className="px-4 py-2 bg-amber-500 hover:bg-amber-400 text-slate-950 rounded-lg font-bold"
              >
                {submittingMined ? 'Refitting & Selecting Next...' : 'Confirm & Propose Next Point'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};
