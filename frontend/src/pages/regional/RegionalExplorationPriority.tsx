import React, { useEffect, useState } from 'react';
import {
  AlertTriangle, BarChart2, ChevronDown, ChevronUp, Compass, Database, Map as MapIcon, ShieldAlert
} from 'lucide-react';
import { api } from '../../services/api';
import type {
  CellExplainResponse,
  MoilMinePoint,
  RegionalInfo,
  RegionalValidationResponse,
} from '../../types/regional';
import { RegionalMap } from './RegionalMap';
import { CellDetailDrawer } from './CellDetailDrawer';
import { ValidationView } from './ValidationView';

interface RegionalExplorationPriorityProps {
  onOpenMineView: (mineId: string) => void;
}

export const RegionalExplorationPriority: React.FC<RegionalExplorationPriorityProps> = ({
  onOpenMineView,
}) => {
  const [regions, setRegions] = useState<RegionalInfo[]>([]);
  const [selectedRegionId, setSelectedRegionId] = useState<string>('maha_mp_odisha');
  const [subTab, setSubTab] = useState<'map' | 'validation'>('map');
  const [showLimitations, setShowLimitations] = useState<boolean>(false);

  const [depositsGeoJson, setDepositsGeoJson] = useState<any>(null);
  const [lineamentsGeoJson, setLineamentsGeoJson] = useState<any>(null);
  const [moilMines, setMoilMines] = useState<MoilMinePoint[]>([]);
  const [validation, setValidation] = useState<RegionalValidationResponse | null>(null);

  const [selectedCell, setSelectedCell] = useState<CellExplainResponse | null>(null);
  const [cellLoading, setCellLoading] = useState<boolean>(false);
  const [cellError, setCellError] = useState<string | null>(null);

  const [pageLoading, setPageLoading] = useState<boolean>(true);
  const [pageError, setPageError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setPageLoading(true);
    setPageError(null);

    api
      .getRegions()
      .then((list) => {
        if (!active) return;
        setRegions(list);
        if (list.length > 0 && !list.find((r) => r.region_id === selectedRegionId)) {
          setSelectedRegionId(list[0].region_id);
        }
      })
      .catch((err) => {
        if (active) setPageError(err.message || 'Failed to load regions configuration.');
      })
      .finally(() => {
        if (active) setPageLoading(false);
      });

    api
      .getRegionalMoilMines()
      .then((mines) => {
        if (active) setMoilMines(mines);
      })
      .catch(() => {});

    return () => {
      active = false;
    };
  }, []);

  const currentRegion = regions.find((r) => r.region_id === selectedRegionId) || null;

  useEffect(() => {
    if (!currentRegion || !currentRegion.is_built) {
      setDepositsGeoJson(null);
      setLineamentsGeoJson(null);
      setValidation(null);
      return;
    }

    let active = true;
    setPageLoading(true);
    setPageError(null);

    Promise.all([
      api.getRegionalDeposits(currentRegion.region_id, true),
      api.getRegionalLineaments(currentRegion.region_id),
      api.getRegionalValidation(currentRegion.region_id),
    ])
      .then(([deps, lins, val]) => {
        if (!active) return;
        setDepositsGeoJson(deps);
        setLineamentsGeoJson(lins);
        setValidation(val);
      })
      .catch((err) => {
        if (active) setPageError(err.message || 'Failed to load regional layers.');
      })
      .finally(() => {
        if (active) setPageLoading(false);
      });

    return () => {
      active = false;
    };
  }, [currentRegion?.region_id, currentRegion?.is_built]);

  const handleMapClick = async (lat: number, lon: number) => {
    if (!currentRegion) return;
    setCellLoading(true);
    setCellError(null);
    try {
      const explained = await api.lookupRegionalCell(currentRegion.region_id, lat, lon);
      setSelectedCell(explained);
    } catch (err: any) {
      setSelectedCell(null);
      setCellError(err.message || 'Selected point is outside the regional grid.');
    } finally {
      setCellLoading(false);
    }
  };

  return (
    <div className="space-y-4 pb-10">
      {/* Permanent Scientific Disclaimer Banner (Rule 2) */}
      <div className="bg-slate-900 border-l-4 border-amber-500 rounded-r-xl p-3.5 flex items-start gap-3 shadow-sm">
        <ShieldAlert className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
        <div className="text-xs text-slate-200">
          <strong className="text-amber-400 uppercase tracking-wide mr-2">Exploration Priority Notice:</strong>
          Ranks areas that resemble known manganese districts. Guides where to explore next. Does not indicate ore at depth.
        </div>
      </div>

      {/* Workspace Header Bar */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-bold text-white flex items-center gap-2">
            <Compass className="w-5 h-5 text-amber-500" />
            Regional Manganese Exploration Priority
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            {currentRegion
              ? `${currentRegion.name} • ${currentRegion.total_cells.toLocaleString()} grid cells (${currentRegion.grid_resolution_km} km) • ${currentRegion.projection_name}`
              : 'Regional prospectivity & spatial cross-validation explorer'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {/* Region Selector */}
          <select
            value={selectedRegionId}
            onChange={(e) => {
              setSelectedRegionId(e.target.value);
              setSelectedCell(null);
            }}
            className="bg-slate-950 border border-slate-700 text-slate-200 text-xs rounded-lg px-3 py-2 focus:outline-none focus:border-amber-500"
          >
            {regions.map((r) => (
              <option key={r.region_id} value={r.region_id}>
                {r.name}
              </option>
            ))}
          </select>

          {/* View Tabs */}
          <div className="bg-slate-950 p-1 rounded-lg border border-slate-800 flex">
            <button
              onClick={() => setSubTab('map')}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold flex items-center gap-1.5 transition ${
                subTab === 'map'
                  ? 'bg-amber-500 text-slate-950'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              <MapIcon className="w-3.5 h-3.5" />
              Exploration Map
            </button>
            <button
              onClick={() => setSubTab('validation')}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold flex items-center gap-1.5 transition ${
                subTab === 'validation'
                  ? 'bg-amber-500 text-slate-950'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              <BarChart2 className="w-3.5 h-3.5" />
              Spatial Validation
            </button>
          </div>
        </div>
      </div>

      {/* Collapsible Scientific Limitations Card */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden">
        <button
          onClick={() => setShowLimitations((v) => !v)}
          className="w-full px-4 py-3 flex items-center justify-between text-xs font-semibold text-slate-300 hover:bg-slate-800/50 transition"
        >
          <span className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-amber-400" />
            Scientific Limitations &amp; Bias Audit (Label Bias, Canopy Cover, Sparse Deposits, Pseudo-Absences)
          </span>
          {showLimitations ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
        </button>
        {showLimitations && (
          <div className="px-4 pb-4 pt-1 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs text-slate-300 border-t border-slate-800">
            <div className="bg-slate-950 p-3 rounded-lg border border-slate-800">
              <strong className="text-amber-400 block mb-1">1. Discovery Label Bias</strong>
              Known deposit catalogs reflect historically accessible outcrops and past prospecting—unexplored terrain under thick cover is under-represented.
            </div>
            <div className="bg-slate-950 p-3 rounded-lg border border-slate-800">
              <strong className="text-amber-400 block mb-1">2. Canopy &amp; Cover Masking</strong>
              Sentinel-2 ratios only sense surface soil/rock exposure. Dense forests (NDVI &gt; 0.45) and alluvium mask alteration halos and are flagged as low-confidence.
            </div>
            <div className="bg-slate-950 p-3 rounded-lg border border-slate-800">
              <strong className="text-amber-400 block mb-1">3. Sparse Positive Labels</strong>
              Economic manganese occurrences are rare (~100 sites over 275,000 km²), increasing uncertainty when transferring models between distinct belts (e.g., Sausar to Odisha).
            </div>
            <div className="bg-slate-950 p-3 rounded-lg border border-slate-800">
              <strong className="text-amber-400 block mb-1">4. Pseudo-Absence Sampling</strong>
              Background points outside 25 km are <em>pseudo-absences</em>, not verified barren drillholes; models are averaged across 5 independent draws to reduce sampling noise.
            </div>
          </div>
        )}
      </div>

      {/* Loading / Error / Unbuilt States */}
      {pageError && (
        <div className="bg-red-950/80 border border-red-700 text-red-200 rounded-xl p-4 text-xs">
          <strong>Error loading Regional Exploration Priority:</strong> {pageError}
        </div>
      )}

      {!pageLoading && currentRegion && !currentRegion.is_built && (
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-8 text-center text-slate-300 space-y-3">
          <Database className="w-10 h-10 text-amber-500 mx-auto" />
          <h3 className="text-base font-bold text-white">Regional Model Artifacts Not Built Yet</h3>
          <p className="text-xs text-slate-400 max-w-lg mx-auto">
            Run the CLI build pipeline to ingest datasets (or generate the labeled synthetic demo), extract 1 km Albers grid features, and compute spatial CV metrics:
          </p>
          <code className="inline-block bg-slate-950 border border-slate-700 px-4 py-2 rounded text-amber-300 text-xs">
            python -m backend.app.regional.build --region {currentRegion.region_id} --synthetic
          </code>
        </div>
      )}

      {pageLoading && (
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-12 text-center text-slate-400 text-xs">
          Loading regional geospatial layers &amp; spatial validation artifacts...
        </div>
      )}

      {/* Main Active Content */}
      {!pageLoading && currentRegion && currentRegion.is_built && (
        <>
          {subTab === 'map' && (
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
              <div className="lg:col-span-8">
                <RegionalMap
                  region={currentRegion}
                  depositsGeoJson={depositsGeoJson}
                  lineamentsGeoJson={lineamentsGeoJson}
                  moilMines={moilMines}
                  selectedCell={selectedCell}
                  onMapClick={handleMapClick}
                  onOpenMineView={onOpenMineView}
                />
              </div>
              <div className="lg:col-span-4">
                <CellDetailDrawer
                  cell={selectedCell}
                  isLoading={cellLoading}
                  error={cellError}
                  moilMines={moilMines}
                  onClose={() => {
                    setSelectedCell(null);
                    setCellError(null);
                  }}
                  onOpenMineView={onOpenMineView}
                />
              </div>
            </div>
          )}

          {subTab === 'validation' && validation && (
            <ValidationView validation={validation} />
          )}
        </>
      )}
    </div>
  );
};
