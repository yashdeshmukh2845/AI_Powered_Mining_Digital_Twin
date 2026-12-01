import React, { useMemo, useState } from 'react';
import {
  MapContainer,
  TileLayer,
  ImageOverlay,
  CircleMarker,
  GeoJSON,
  Tooltip,
  Popup,
  Rectangle,
  useMapEvents,
} from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import { Layers, SlidersHorizontal, Eye } from 'lucide-react';
import type { LatLngBoundsExpression } from 'leaflet';
import type { CellExplainResponse, MoilMinePoint, RegionalInfo } from '../../types/regional';
import { api } from '../../services/api';

interface RegionalMapProps {
  region: RegionalInfo;
  depositsGeoJson: any;
  lineamentsGeoJson: any;
  moilMines: MoilMinePoint[];
  selectedCell: CellExplainResponse | null;
  onMapClick: (lat: number, lon: number) => void;
  onOpenMineView: (mineId: string) => void;
}

const ClickHandler: React.FC<{ onClick: (lat: number, lon: number) => void }> = ({ onClick }) => {
  useMapEvents({
    click(e) {
      onClick(e.latlng.lat, e.latlng.lng);
    },
  });
  return null;
};

export const RegionalMap: React.FC<RegionalMapProps> = ({
  region,
  depositsGeoJson,
  lineamentsGeoJson,
  moilMines,
  selectedCell,
  onMapClick,
  onOpenMineView,
}) => {
  const [minScore, setMinScore] = useState<number>(0.0);
  const [showHeatmap, setShowHeatmap] = useState<boolean>(true);
  const [showDeposits, setShowDeposits] = useState<boolean>(true);
  const [showPseudoAbsences, setShowPseudoAbsences] = useState<boolean>(false);
  const [showLineaments, setShowLineaments] = useState<boolean>(true);
  const [showMoilMines, setShowMoilMines] = useState<boolean>(true);
  const [heatmapOpacity, setHeatmapOpacity] = useState<number>(0.82);

  const [minLon, minLat, maxLon, maxLat] = region.bbox;
  const center: [number, number] = [(minLat + maxLat) / 2, (minLon + maxLon) / 2];
  const bounds: LatLngBoundsExpression = [
    [minLat, minLon],
    [maxLat, maxLon],
  ];

  const heatmapUrl = useMemo(
    () => api.getRegionalHeatmapUrl(region.region_id, minScore),
    [region.region_id, minScore]
  );

  const { knownDeposits, pseudoAbsences } = useMemo(() => {
    const features = depositsGeoJson?.features || [];
    return {
      knownDeposits: features.filter((f: any) => f.properties?.point_type === 'known_deposit'),
      pseudoAbsences: features.filter((f: any) => f.properties?.point_type === 'pseudo_absence'),
    };
  }, [depositsGeoJson]);

  const selectedCellBounds: LatLngBoundsExpression | null = selectedCell
    ? [
        [selectedCell.centroid_lat - 0.005, selectedCell.centroid_lon - 0.005],
        [selectedCell.centroid_lat + 0.005, selectedCell.centroid_lon + 0.005],
      ]
    : null;

  return (
    <div className="flex flex-col gap-3">
      {/* Control Bar: Score Threshold Slider & Layer Toggles */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-3.5 flex flex-wrap items-center justify-between gap-4 text-xs text-slate-200">
        <div className="flex items-center gap-3 min-w-[260px]">
          <SlidersHorizontal className="w-4 h-4 text-amber-400 shrink-0" />
          <div className="flex-1">
            <div className="flex justify-between mb-1">
              <span className="font-semibold text-slate-300">Priority Score Threshold</span>
              <span className="font-mono text-amber-400 font-bold">&ge; {minScore.toFixed(2)}</span>
            </div>
            <input
              type="range"
              min={0}
              max={0.95}
              step={0.05}
              value={minScore}
              onChange={(e) => setMinScore(parseFloat(e.target.value))}
              className="w-full accent-amber-500 cursor-pointer"
            />
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Eye className="w-3.5 h-3.5 text-slate-400" />
          <span className="text-slate-400 text-[11px]">Opacity:</span>
          <input
            type="range"
            min={0.25}
            max={1.0}
            step={0.05}
            value={heatmapOpacity}
            onChange={(e) => setHeatmapOpacity(parseFloat(e.target.value))}
            className="w-20 accent-amber-500 cursor-pointer"
          />
        </div>

        {/* Layer Checkboxes */}
        <div className="flex flex-wrap items-center gap-3">
          <Layers className="w-4 h-4 text-slate-400" />
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={showHeatmap}
              onChange={(e) => setShowHeatmap(e.target.checked)}
              className="accent-amber-500"
            />
            <span>Priority Raster (1 km)</span>
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={showDeposits}
              onChange={(e) => setShowDeposits(e.target.checked)}
              className="accent-orange-500"
            />
            <span>Known Deposits ({knownDeposits.length})</span>
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={showPseudoAbsences}
              onChange={(e) => setShowPseudoAbsences(e.target.checked)}
              className="accent-slate-400"
            />
            <span>Pseudo-Absences</span>
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={showLineaments}
              onChange={(e) => setShowLineaments(e.target.checked)}
              className="accent-cyan-400"
            />
            <span>Lineaments</span>
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={showMoilMines}
              onChange={(e) => setShowMoilMines(e.target.checked)}
              className="accent-emerald-400"
            />
            <span>MOIL Mines</span>
          </label>
        </div>
      </div>

      {/* Map Viewport */}
      <div className="relative h-[560px] w-full rounded-xl overflow-hidden border border-slate-800 shadow-lg bg-slate-950">
        <MapContainer
          center={center}
          zoom={7}
          minZoom={6}
          maxZoom={13}
          style={{ height: '100%', width: '100%' }}
        >
          <TileLayer
            attribution='&copy; OpenStreetMap contributors'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <ClickHandler onClick={onMapClick} />

          {/* Belt Bounding Box */}
          <Rectangle
            bounds={bounds}
            pathOptions={{ color: '#f59e0b', weight: 1.5, dashArray: '6 4', fill: false }}
          />

          {/* Pre-rendered 275k-cell Cividis Priority Heatmap Overlay */}
          {showHeatmap && (
            <ImageOverlay
              key={heatmapUrl}
              url={heatmapUrl}
              bounds={bounds}
              opacity={heatmapOpacity}
            />
          )}

          {/* Structural Lineaments */}
          {showLineaments && lineamentsGeoJson?.features && (
            <GeoJSON
              key={`lin-${region.region_id}`}
              data={lineamentsGeoJson}
              style={() => ({
                color: '#22d3ee',
                weight: 2,
                dashArray: '5 4',
                opacity: 0.85,
              })}
              onEachFeature={(feature, layer) => {
                if (feature.properties?.lineament_id) {
                  layer.bindTooltip(
                    `${feature.properties.lineament_id} (${feature.properties.lineament_type || 'fault'})`,
                    { sticky: true }
                  );
                }
              }}
            />
          )}

          {/* Pseudo-Absence Sample Points (> 25km exclusion) */}
          {showPseudoAbsences &&
            pseudoAbsences.map((f: any, idx: number) => {
              const [lon, lat] = f.geometry.coordinates;
              return (
                <CircleMarker
                  key={`pa-${idx}`}
                  center={[lat, lon]}
                  radius={3.5}
                  pathOptions={{
                    color: '#94a3b8',
                    fillColor: '#1e293b',
                    fillOpacity: 0.7,
                    weight: 1.5,
                  }}
                >
                  <Tooltip>{f.properties.name}</Tooltip>
                </CircleMarker>
              );
            })}

          {/* Known Deposits */}
          {showDeposits &&
            knownDeposits.map((f: any, idx: number) => {
              const [lon, lat] = f.geometry.coordinates;
              return (
                <CircleMarker
                  key={`dep-${idx}`}
                  center={[lat, lon]}
                  radius={4.5}
                  pathOptions={{
                    color: '#ffffff',
                    fillColor: '#f97316',
                    fillOpacity: 0.95,
                    weight: 1.2,
                  }}
                >
                  <Tooltip>
                    <div className="text-xs">
                      <strong>{f.properties.name}</strong>
                      <br />
                      Status: {f.properties.status} | Region: {f.properties.sub_region}
                    </div>
                  </Tooltip>
                </CircleMarker>
              );
            })}

          {/* Existing MOIL Mines */}
          {showMoilMines &&
            moilMines.map((mine) => (
              <CircleMarker
                key={mine.mine_id}
                center={[mine.latitude, mine.longitude]}
                radius={7}
                pathOptions={{
                  color: '#ffffff',
                  fillColor: '#10b981',
                  fillOpacity: 1,
                  weight: 2,
                }}
              >
                <Popup>
                  <div className="text-xs space-y-1.5">
                    <strong className="block text-slate-900">{mine.name}</strong>
                    <span className="text-slate-600 block">
                      {mine.district}, {mine.state} ({mine.code})
                    </span>
                    <button
                      onClick={() => onOpenMineView(mine.mine_id)}
                      className="mt-1 px-2.5 py-1 bg-amber-500 text-slate-950 font-bold rounded text-[11px] hover:bg-amber-400"
                    >
                      Open mine view
                    </button>
                  </div>
                </Popup>
                <Tooltip direction="top">MOIL Mine: {mine.name}</Tooltip>
              </CircleMarker>
            ))}

          {/* Selected Cell Box Highlight */}
          {selectedCellBounds && (
            <Rectangle
              bounds={selectedCellBounds}
              pathOptions={{ color: '#ffffff', weight: 2.5, fillColor: '#fde047', fillOpacity: 0.4 }}
            />
          )}
        </MapContainer>

        {/* Color-blind-safe Cividis Legend Overlay */}
        <div className="absolute bottom-3 left-3 z-[1000] bg-slate-950/90 border border-slate-700 rounded-lg px-3 py-2 text-[11px] text-slate-200 shadow-lg">
          <div className="font-semibold mb-1 text-slate-300">Priority Score (Cividis Color-Blind Safe)</div>
          <div className="flex items-center gap-2">
            <span className="text-slate-400 font-mono">0.0</span>
            <div
              className="w-36 h-2.5 rounded"
              style={{
                background:
                  'linear-gradient(to right, rgb(0,32,76), rgb(66,78,107), rgb(141,134,114), rgb(226,200,86), rgb(253,231,37))',
              }}
            />
            <span className="text-amber-300 font-mono">1.0</span>
          </div>
          <div className="flex items-center gap-3 mt-1.5 text-[10px] text-slate-400">
            <span className="flex items-center gap-1">
              <span className="w-2.5 h-2.5 rounded-full bg-orange-500 inline-block border border-white" />
              Deposit
            </span>
            <span className="flex items-center gap-1">
              <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 inline-block border border-white" />
              MOIL Mine
            </span>
            <span className="flex items-center gap-1">
              <span className="w-3 h-0.5 bg-cyan-400 inline-block" />
              Lineament
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};
