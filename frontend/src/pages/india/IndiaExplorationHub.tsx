import React, { useEffect, useState } from 'react';
import { Compass, Cpu, Upload } from 'lucide-react';
import { api } from '../../services/api';
import type { IndiaMineItem, NationalGridPoint, NationalRegionMeta } from '../../types/india';
import { IndiaHomeMap } from './IndiaHomeMap';
import { MinePlanningView } from './MinePlanningView';
import { CsvImportWizard } from './CsvImportWizard';

interface IndiaExplorationHubProps {
  onNavigateLiveDemo: () => void;
}

export const IndiaExplorationHub: React.FC<IndiaExplorationHubProps> = ({
  onNavigateLiveDemo,
}) => {
  const [mines, setMines] = useState<IndiaMineItem[]>([]);
  const [gridPoints, setGridPoints] = useState<NationalGridPoint[]>([]);
  const [regions, setRegions] = useState<NationalRegionMeta[]>([]);

  const [selectedMine, setSelectedMine] = useState<IndiaMineItem | null>(null);
  const [lookupResult, setLookupResult] = useState<any>(null);
  const [showImportWizard, setShowImportWizard] = useState<boolean>(false);
  const [refreshTrigger, setRefreshTrigger] = useState<number>(0);

  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const loadIndiaOverview = async () => {
    setLoading(true);
    setError(null);
    try {
      const [mRes, gRes] = await Promise.all([
        api.getIndiaMines(),
        api.getIndiaNationalGrid(0),
      ]);
      setMines(mRes.mines);
      setGridPoints(gRes.points);
      setRegions(gRes.regions);
      if (selectedMine) {
        const refreshed = mRes.mines.find((m) => m.mine_id === selectedMine.mine_id);
        if (refreshed) setSelectedMine(refreshed);
      }
    } catch (err: any) {
      setError(err.message || 'Failed to load India-wide manganese workspace.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadIndiaOverview();
  }, [refreshTrigger]);

  const handleMapLookup = async (lat: number, lon: number) => {
    try {
      const res = await api.lookupIndiaPoint(lat, lon);
      setLookupResult(res);
    } catch {
      setLookupResult(null);
    }
  };

  return (
    <div className="space-y-3 pb-10">
      {/* Show outer Hub header ONLY on All-India overview (MinePlanningView renders its own bar) */}
      {!selectedMine && (
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <Compass className="w-5 h-5 text-amber-500" />
              India Manganese Exploration &amp; Active Mine Planning
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              {regions.length} manganese belts &bull; {mines.length} catalogued mines &bull; Click any mine to enter lease planning
            </p>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              onClick={() => setShowImportWizard(true)}
              className="px-3.5 py-2 bg-cyan-900/70 hover:bg-cyan-800 text-cyan-200 border border-cyan-700 text-xs font-semibold rounded-lg flex items-center gap-1.5"
            >
              <Upload className="w-3.5 h-3.5" />
              Import CSV / XLSX
            </button>
            <button
              onClick={onNavigateLiveDemo}
              className="px-3.5 py-2 bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-bold rounded-lg flex items-center gap-1.5"
            >
              <Cpu className="w-3.5 h-3.5" />
              Live Model Demo
            </button>
          </div>
        </div>
      )}

      {error && (
        <div className="bg-red-950/80 border border-red-700 text-red-200 rounded-xl p-4 text-xs">
          <strong>Error:</strong> {error}
        </div>
      )}

      {loading && !selectedMine ? (
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-12 text-center text-xs text-slate-400">
          Loading India-wide manganese belts &amp; mine catalogue...
        </div>
      ) : selectedMine ? (
        <MinePlanningView
          mine={selectedMine}
          onBack={() => setSelectedMine(null)}
          onOpenImport={() => setShowImportWizard(true)}
          refreshTrigger={refreshTrigger}
        />
      ) : (
        <IndiaHomeMap
          mines={mines}
          gridPoints={gridPoints}
          regions={regions}
          onSelectMine={(mine) => setSelectedMine(mine)}
          onMapLookup={handleMapLookup}
          lookupResult={lookupResult}
        />
      )}

      {showImportWizard && (
        <CsvImportWizard
          mines={mines}
          defaultMineId={selectedMine?.mine_id}
          onClose={() => setShowImportWizard(false)}
          onCommitted={(mineId) => {
            setShowImportWizard(false);
            setRefreshTrigger((n) => n + 1);
            const found = mines.find((m) => m.mine_id === mineId);
            if (found) setSelectedMine(found);
          }}
        />
      )}
    </div>
  );
};
