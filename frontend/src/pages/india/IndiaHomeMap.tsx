import React, { useMemo, useState } from 'react';
import {
  MapContainer,
  TileLayer,
  CircleMarker,
  ImageOverlay,
  Rectangle,
  Tooltip,
  useMapEvents,
} from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import { Layers, MapPin, Search, SlidersHorizontal, ArrowRight } from 'lucide-react';
import type { LatLngBoundsExpression } from 'leaflet';
import type { IndiaMineItem, NationalGridPoint, NationalRegionMeta } from '../../types/india';

interface IndiaHomeMapProps {
  mines: IndiaMineItem[];
  gridPoints: NationalGridPoint[];
  regions: NationalRegionMeta[];
  onSelectMine: (mine: IndiaMineItem) => void;
  onMapLookup: (lat: number, lon: number) => void;
  lookupResult: any;
}

const MapClickWatcher: React.FC<{ onClick: (lat: number, lon: number) => void }> = ({ onClick }) => {
  useMapEvents({
    click(e) {
      onClick(e.latlng.lat, e.latlng.lng);
    },
  });
  return null;
};

export const IndiaHomeMap: React.FC<IndiaHomeMapProps> = ({
  mines,
  gridPoints,
  regions,
  onSelectMine,
  onMapLookup,
  lookupResult,
}) => {
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [selectedBelt, setSelectedBelt] = useState<string>('all');
  const [minScore, setMinScore] = useState<number>(30);
  const [showNationalHeatmap, setShowNationalHeatmap] = useState<boolean>(true);
  const [showBeltOutlines, setShowBeltOutlines] = useState<boolean>(true);

  const filteredMines = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return mines.filter((m) => {
      if (selectedBelt !== 'all' && m.belt_region_id !== selectedBelt) return false;
      if (!q) return true;
      return (
        m.name.toLowerCase().includes(q) ||
        m.state.toLowerCase().includes(q) ||
        m.district.toLowerCase().includes(q) ||
        m.company.toLowerCase().includes(q) ||
        m.mine_id.toLowerCase().includes(q)
      );
    });
  }, [mines, searchQuery, selectedBelt]);

  const visibleGridPoints = useMemo(() => {
    return gridPoints.filter((pt) => {
      if (selectedBelt !== 'all' && pt.region_id !== selectedBelt) return false;
      return pt.priority_score >= minScore;
    });
  }, [gridPoints, selectedBelt, minScore]);

  const getMarkerColor = (ds: string) => {
    if (ds === 'public_real') return '#10b981'; // emerald
    if (ds === 'uploaded') return '#06b6d4'; // cyan
    return '#f59e0b'; // amber for synthetic
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
      {/* Left: National Map & Filter Controls */}
      <div className="lg:col-span-8 space-y-3">
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-200">
          <div className="flex items-center gap-2">
            <Layers className="w-4 h-4 text-amber-400" />
            <select
              value={selectedBelt}
              onChange={(e) => setSelectedBelt(e.target.value)}
              className="bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-amber-500"
            >
              <option value="all">All Indian Manganese Belts ({regions.length})</option>
              {regions.map((r) => (
                <option key={r.region_id} value={r.region_id}>
                  {r.name}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-2.5 min-w-[210px]">
            <SlidersHorizontal className="w-3.5 h-3.5 text-amber-400" />
            <span className="text-slate-400">10km Score &ge; {minScore}</span>
            <input
              type="range"
              min={0}
              max={90}
              step={10}
              value={minScore}
              onChange={(e) => setMinScore(Number(e.target.value))}
              className="w-24 accent-amber-500 cursor-pointer"
            />
          </div>

          <div className="flex items-center gap-3">
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={showNationalHeatmap}
                onChange={(e) => setShowNationalHeatmap(e.target.checked)}
                className="accent-amber-500"
              />
              <span>Belt Rasters &amp; 10km Grid</span>
            </label>
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={showBeltOutlines}
                onChange={(e) => setShowBeltOutlines(e.target.checked)}
                className="accent-cyan-400"
              />
              <span>Belt Bounds</span>
            </label>
          </div>
        </div>

        <div className="relative h-[560px] w-full rounded-xl overflow-hidden border border-slate-800 shadow-lg bg-slate-950">
          <MapContainer center={[20.5, 79.5]} zoom={5} minZoom={4} maxZoom={12} style={{ height: '100%', width: '100%' }}>
            <TileLayer
              attribution="&copy; OpenStreetMap contributors"
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            />
            <MapClickWatcher onClick={onMapLookup} />

            {/* Belt Bounding Boxes & Pre-rendered Cividis Raster Overlays */}
            {regions.map((reg) => {
              if (selectedBelt !== 'all' && reg.region_id !== selectedBelt) return null;
              const [minLon, minLat, maxLon, maxLat] = reg.bbox;
              const bounds: LatLngBoundsExpression = [
                [minLat, minLon],
                [maxLat, maxLon],
              ];
              return (
                <React.Fragment key={reg.region_id}>
                  {showNationalHeatmap && reg.is_built && (
                    <ImageOverlay
                      url={`${reg.heatmap_url}?min_score=${(minScore / 100).toFixed(2)}`}
                      bounds={bounds}
                      opacity={0.72}
                    />
                  )}
                  {showBeltOutlines && (
                    <Rectangle
                      bounds={bounds}
                      pathOptions={{ color: '#22d3ee', weight: 1.3, dashArray: '5 4', fill: false }}
                    >
                      <Tooltip sticky>{reg.name}</Tooltip>
                    </Rectangle>
                  )}
                </React.Fragment>
              );
            })}

            {/* Sampled 10km High-Priority Hotspots */}
            {showNationalHeatmap &&
              visibleGridPoints.slice(0, 1200).map((pt) => (
                <CircleMarker
                  key={pt.cell_id}
                  center={[pt.lat, pt.lon]}
                  radius={2.5}
                  pathOptions={{
                    stroke: false,
                    fillColor: pt.priority_score >= 70 ? '#fde725' : '#8d8672',
                    fillOpacity: 0.45,
                  }}
                />
              ))}

            {/* India Manganese Mines Coloured by Data Source */}
            {filteredMines.map((m) => (
              <CircleMarker
                key={m.mine_id}
                center={[m.lat, m.lon]}
                radius={8}
                eventHandlers={{
                  click: () => onSelectMine(m),
                }}
                pathOptions={{
                  color: '#ffffff',
                  fillColor: getMarkerColor(m.data_source),
                  fillOpacity: 1.0,
                  weight: 2,
                }}
              >
                <Tooltip direction="top">
                  <div className="text-xs">
                    <strong>{m.name}</strong> ({m.mine_id})<br />
                    {m.district}, {m.state} &bull; {m.status}<br />
                    Data: <span className="uppercase font-semibold">{m.data_source}</span> | Assays: {m.assay_count}
                  </div>
                </Tooltip>
              </CircleMarker>
            ))}
          </MapContainer>

          {/* Legend */}
          <div className="absolute bottom-3 left-3 z-[1000] bg-slate-950/90 border border-slate-700 rounded-lg px-3 py-2 text-[11px] text-slate-200 space-y-1">
            <div className="font-semibold text-slate-300">Mine Markers by Data Availability</div>
            <div className="flex flex-wrap gap-3 text-[10px]">
              <span className="flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 border border-white inline-block" />
                Public Real
              </span>
              <span className="flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-full bg-cyan-500 border border-white inline-block" />
                Uploaded CSV
              </span>
              <span className="flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-full bg-amber-500 border border-white inline-block" />
                Synthetic Demo
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Right: Mine Search & Catalogue Drawer */}
      <div className="lg:col-span-4 bg-slate-900 border border-slate-800 rounded-xl p-4 flex flex-col gap-3 max-h-[630px]">
        <div>
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <MapPin className="w-4 h-4 text-amber-500" />
            Indian Manganese Mines ({filteredMines.length})
          </h3>
          <p className="text-[11px] text-slate-400 mt-0.5">
            Select any mine to fly into its lease area, inspect candidate blocks, and launch Next-Point planning.
          </p>
        </div>

        <div className="relative">
          <Search className="w-4 h-4 text-slate-500 absolute left-3 top-2.5" />
          <input
            type="text"
            placeholder="Search mine, district, state, company..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-9 pr-3 py-2 bg-slate-950 border border-slate-700 rounded-lg text-xs text-slate-200 focus:outline-none focus:border-amber-500"
          />
        </div>

        {lookupResult && (
          <div className="bg-slate-950 border border-cyan-800/70 rounded-lg p-2.5 text-[11px] text-slate-200">
            <div className="flex justify-between items-center">
              <strong className="text-cyan-400">Map Probe ({lookupResult.region_id})</strong>
              <span className="font-mono text-amber-400 font-bold">
                Score {lookupResult.priority_score_100}/100
              </span>
            </div>
            <p className="text-slate-400 mt-0.5">
              {lookupResult.top_drivers?.[0] || 'Regional point inspected'}
            </p>
          </div>
        )}

        <div className="flex-1 overflow-y-auto space-y-2 pr-1">
          {filteredMines.map((m) => (
            <button
              key={m.mine_id}
              onClick={() => onSelectMine(m)}
              className="w-full text-left bg-slate-950 hover:bg-slate-800/80 border border-slate-800 hover:border-amber-500/60 rounded-lg p-3 transition group"
            >
              <div className="flex justify-between items-start gap-2">
                <div>
                  <div className="text-xs font-bold text-white group-hover:text-amber-400 transition">
                    {m.name}
                  </div>
                  <div className="text-[11px] text-slate-400">
                    {m.district}, {m.state} &bull; {m.company}
                  </div>
                </div>
                <span
                  className={`text-[10px] px-1.5 py-0.5 rounded font-semibold uppercase shrink-0 ${
                    m.data_source === 'uploaded'
                      ? 'bg-cyan-950 text-cyan-300 border border-cyan-800'
                      : m.data_source === 'public_real'
                      ? 'bg-emerald-950 text-emerald-300 border border-emerald-800'
                      : 'bg-amber-950 text-amber-300 border border-amber-800'
                  }`}
                >
                  {m.data_source}
                </span>
              </div>
              <div className="flex items-center justify-between mt-2 text-[11px] text-slate-400">
                <span>
                  {m.assay_count >= 15
                    ? `Kriging (${m.assay_count} assays)`
                    : m.assay_count >= 3
                    ? `Quantile GBM (${m.assay_count} assays)`
                    : 'No assay data yet'}
                </span>
                <span className="text-amber-400 font-semibold flex items-center gap-1">
                  Open lease
                  <ArrowRight className="w-3 h-3" />
                </span>
              </div>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
};
