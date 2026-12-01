import React from 'react';
import {
  AlertTriangle, CheckCircle2, Compass, ExternalLink, Info, Pickaxe, TrendingDown, TrendingUp, X
} from 'lucide-react';
import type { CellExplainResponse, MoilMinePoint } from '../../types/regional';

interface CellDetailDrawerProps {
  cell: CellExplainResponse | null;
  isLoading: boolean;
  error: string | null;
  moilMines: MoilMinePoint[];
  onClose: () => void;
  onOpenMineView: (mineId: string) => void;
}

export const CellDetailDrawer: React.FC<CellDetailDrawerProps> = ({
  cell,
  isLoading,
  error,
  moilMines,
  onClose,
  onOpenMineView,
}) => {
  if (!cell && !isLoading && !error) {
    return (
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 text-center h-full flex flex-col items-center justify-center text-slate-400">
        <Compass className="w-10 h-10 text-amber-500/70 mb-3" />
        <h3 className="text-sm font-bold text-slate-200 mb-1">Click Any 1 km Cell on the Map</h3>
        <p className="text-xs text-slate-400 max-w-xs leading-relaxed">
          Inspect the calibrated exploration priority score, percentile rank, surface vegetation confidence, top-3 SHAP geological drivers, and nearby MOIL mines.
        </p>
      </div>
    );
  }

  if (isLoading) {
    return (
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 h-full flex flex-col items-center justify-center text-slate-400">
        <div className="w-7 h-7 border-2 border-amber-500 border-t-transparent rounded-full animate-spin mb-3" />
        <p className="text-xs font-medium">Computing TreeSHAP feature attributions...</p>
      </div>
    );
  }

  if (error || !cell) {
    return (
      <div className="bg-slate-900 border border-red-900/60 rounded-xl p-5 text-xs text-red-300">
        <div className="flex justify-between items-center mb-2">
          <strong className="text-red-400">Cell Lookup Notice</strong>
          <button onClick={onClose} className="text-slate-400 hover:text-white">
            <X className="w-4 h-4" />
          </button>
        </div>
        <p>{error || 'Click inside the highlighted region boundary to inspect a grid cell.'}</p>
      </div>
    );
  }

  const matchedMine = cell.nearest_moil_mine_id
    ? moilMines.find((m) => m.mine_id === cell.nearest_moil_mine_id)
    : null;

  const subRegionLabel: Record<string, string> = {
    maharashtra: 'Maharashtra (Southern Sausar Belt)',
    madhya_pradesh: 'Madhya Pradesh (Northern Sausar Belt)',
    odisha: 'Odisha (Iron Ore / Gangpur Belt)',
  };

  return (
    <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 flex flex-col gap-4 h-full overflow-y-auto max-h-[680px] text-slate-200">
      {/* Header */}
      <div className="flex items-start justify-between border-b border-slate-800 pb-3">
        <div>
          <div className="flex items-center gap-2">
            <span className="text-[11px] font-mono bg-slate-800 text-amber-400 px-2 py-0.5 rounded">
              {cell.cell_id}
            </span>
            <span className="text-[10px] uppercase tracking-wider px-2 py-0.5 rounded bg-slate-800 text-slate-300">
              {cell.data_source}
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1.5">
            {cell.centroid_lat.toFixed(4)}°N, {cell.centroid_lon.toFixed(4)}°E
          </p>
          <p className="text-[11px] text-slate-400">
            {subRegionLabel[cell.sub_region] || cell.sub_region}
          </p>
        </div>
        <button
          onClick={onClose}
          className="text-slate-400 hover:text-white p-1 rounded hover:bg-slate-800"
          title="Close Cell Inspector"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      {/* Priority Score & Percentile */}
      <div className="grid grid-cols-2 gap-3">
        <div className="bg-slate-950 border border-slate-800 rounded-lg p-3">
          <span className="text-[10px] uppercase tracking-wider text-slate-400 block">Priority Score</span>
          <span className="text-2xl font-bold text-amber-400">{cell.priority_score.toFixed(3)}</span>
          <span className="text-[10px] text-slate-500 block mt-0.5">Scale 0.000 – 1.000</span>
        </div>
        <div className="bg-slate-950 border border-slate-800 rounded-lg p-3">
          <span className="text-[10px] uppercase tracking-wider text-slate-400 block">Regional Rank</span>
          <span className="text-2xl font-bold text-emerald-400">
            {cell.priority_percentile.toFixed(1)}<span className="text-sm font-normal">th</span>
          </span>
          <span className="text-[10px] text-slate-500 block mt-0.5">Belt-wide percentile</span>
        </div>
      </div>

      {/* Surface Cover Confidence Warning (Rule 5) */}
      <div
        className={`rounded-lg p-3 border text-xs flex items-start gap-2.5 ${
          cell.low_confidence_cover
            ? 'bg-amber-950/60 border-amber-700/70 text-amber-200'
            : 'bg-emerald-950/40 border-emerald-800/60 text-emerald-200'
        }`}
      >
        {cell.low_confidence_cover ? (
          <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
        ) : (
          <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
        )}
        <div>
          <strong className="block font-semibold">
            {cell.low_confidence_cover ? 'Low Confidence — Dense Surface Cover' : 'Adequate Bedrock Exposure'}
          </strong>
          <span className="text-[11px] opacity-90 leading-snug block mt-0.5">
            {cell.low_confidence_cover
              ? `NDVI is ${(cell.features.ndvi ?? 0).toFixed(2)} (> 0.45). Optical satellite spectral ratios cannot see rock reliably beneath dense canopy or agricultural cover.`
              : `NDVI is ${(cell.features.ndvi ?? 0).toFixed(2)}. Surface rock & soil mineral indices have lower vegetation attenuation.`}
          </span>
        </div>
      </div>

      {/* Linked MOIL Mine Card (Rule / Change 9: "Open mine view") */}
      {cell.nearest_moil_mine_id && (
        <div className="bg-amber-500/10 border border-amber-500/40 rounded-lg p-3 flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 text-amber-400 text-xs font-bold">
              <Pickaxe className="w-3.5 h-3.5 shrink-0" />
              <span className="truncate">{matchedMine ? matchedMine.name : cell.nearest_moil_mine_id}</span>
            </div>
            <p className="text-[11px] text-slate-300 mt-0.5">
              Existing MOIL mine {cell.nearest_moil_mine_dist_km?.toFixed(1)} km away
            </p>
          </div>
          <button
            onClick={() => onOpenMineView(cell.nearest_moil_mine_id!)}
            className="px-3 py-1.5 bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-bold rounded-lg shrink-0 flex items-center gap-1.5 transition"
          >
            Open mine view
            <ExternalLink className="w-3 h-3" />
          </button>
        </div>
      )}

      {/* Top-3 SHAP Drivers (Direction + Relative Magnitude ONLY) */}
      <div>
        <h4 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2 flex items-center gap-1.5">
          <Info className="w-3.5 h-3.5 text-amber-400" />
          Top Geological Drivers (SHAP)
        </h4>
        <ul className="space-y-1.5 mb-3">
          {cell.top_drivers.map((txt, idx) => (
            <li
              key={idx}
              className="text-xs bg-slate-950 border border-slate-800 rounded-md px-2.5 py-2 text-slate-200 leading-snug"
            >
              {txt}
            </li>
          ))}
        </ul>

        <div className="space-y-2">
          {cell.shap_contributions.slice(0, 6).map((item) => {
            const up = item.direction === 'increases_priority';
            return (
              <div key={item.feature} className="text-[11px]">
                <div className="flex justify-between items-center mb-0.5">
                  <span className="text-slate-300 truncate pr-2">{item.display_name}</span>
                  <span className={`font-mono shrink-0 flex items-center gap-1 ${up ? 'text-emerald-400' : 'text-rose-400'}`}>
                    {up ? <TrendingUp className="w-3 h-3" /> : <TrendingDown className="w-3 h-3" />}
                    {up ? '+' : '-'}{item.relative_magnitude_pct.toFixed(0)}%
                  </span>
                </div>
                <div className="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden">
                  <div
                    className={`h-full rounded-full ${up ? 'bg-emerald-500' : 'bg-rose-500'}`}
                    style={{ width: `${Math.min(100, item.relative_magnitude_pct * 2)}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Key Underlying Measurements */}
      <div className="border-t border-slate-800 pt-3">
        <h4 className="text-[11px] font-bold uppercase tracking-wider text-slate-400 mb-2">
          Cell Measurements (Albers Equal Area Grid)
        </h4>
        <div className="grid grid-cols-2 gap-1.5 text-[11px]">
          <div className="bg-slate-950 px-2 py-1.5 rounded flex justify-between">
            <span className="text-slate-400">Dist. Fav. Unit</span>
            <span className="font-mono text-slate-200">{cell.features.dist_favourable_unit_km?.toFixed(1)} km</span>
          </div>
          <div className="bg-slate-950 px-2 py-1.5 rounded flex justify-between">
            <span className="text-slate-400">Dist. Lineament</span>
            <span className="font-mono text-slate-200">{cell.features.dist_nearest_lineament_km?.toFixed(1)} km</span>
          </div>
          <div className="bg-slate-950 px-2 py-1.5 rounded flex justify-between">
            <span className="text-slate-400">Bouguer Gravity</span>
            <span className="font-mono text-slate-200">{cell.features.gravity_bouguer_mgal?.toFixed(1)} mGal</span>
          </div>
          <div className="bg-slate-950 px-2 py-1.5 rounded flex justify-between">
            <span className="text-slate-400">Mag. Anomaly</span>
            <span className="font-mono text-slate-200">{cell.features.magnetic_anomaly_nT?.toFixed(0)} nT</span>
          </div>
          <div className="bg-slate-950 px-2 py-1.5 rounded flex justify-between">
            <span className="text-slate-400">Ferric Iron (B4/B2)</span>
            <span className="font-mono text-slate-200">{cell.features.ferric_iron_ratio?.toFixed(2)}</span>
          </div>
          <div className="bg-slate-950 px-2 py-1.5 rounded flex justify-between">
            <span className="text-slate-400">Elevation / Slope</span>
            <span className="font-mono text-slate-200">{cell.features.elevation_m?.toFixed(0)}m / {cell.features.slope_deg?.toFixed(1)}°</span>
          </div>
        </div>
      </div>
    </div>
  );
};
