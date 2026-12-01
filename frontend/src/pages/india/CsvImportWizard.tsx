import React, { useState } from 'react';
import {
  AlertCircle, CheckCircle2, Download, FileSpreadsheet, Upload, X
} from 'lucide-react';
import { api } from '../../services/api';
import type { IndiaMineItem } from '../../types/india';

interface CsvImportWizardProps {
  mines: IndiaMineItem[];
  defaultMineId?: string;
  onClose: () => void;
  onCommitted: (mineId: string) => void;
}

export const CsvImportWizard: React.FC<CsvImportWizardProps> = ({
  mines,
  defaultMineId,
  onClose,
  onCommitted,
}) => {
  const [file, setFile] = useState<File | null>(null);
  const [targetMineId, setTargetMineId] = useState<string>(defaultMineId || '');
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<any>(null);
  const [commitResult, setCommitResult] = useState<any>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const runPreview = async (selectedFile: File, customMapping?: Record<string, string>) => {
    setLoading(true);
    setError(null);
    setCommitResult(null);
    try {
      const fd = new FormData();
      fd.append('file', selectedFile);
      if (customMapping) {
        fd.append('mapping_json', JSON.stringify(customMapping));
      }
      const res = await api.previewIndiaCsvImport(fd);
      setPreview(res);
      const nextMap: Record<string, string> = {};
      Object.entries(res.mapping || {}).forEach(([k, v]) => {
        if (v) nextMap[k] = String(v);
      });
      setMapping(nextMap);
    } catch (err: any) {
      setError(err.message || 'Preview failed');
    } finally {
      setLoading(false);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setFile(f);
    runPreview(f);
  };

  const handleCommit = async () => {
    if (!preview?.all_valid_rows?.length) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.commitIndiaCsvImport(targetMineId || null, preview.all_valid_rows);
      setCommitResult(res);
    } catch (err: any) {
      setError(err.message || 'Commit failed');
    } finally {
      setLoading(false);
    }
  };

  const canonicalFields = [
    { key: 'lat', label: 'Latitude *' },
    { key: 'lon', label: 'Longitude *' },
    { key: 'mn_pct', label: 'Mn % Grade' },
    { key: 'fe_pct', label: 'Fe %' },
    { key: 'sio2_pct', label: 'SiO2 %' },
    { key: 'depth', label: 'Depth (m)' },
    { key: 'name', label: 'Sample / Hole Name' },
    { key: 'type', label: 'Type (assay/occurrence)' },
  ];

  return (
    <div className="fixed inset-0 z-[2000] bg-slate-950/80 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-slate-900 border border-slate-700 rounded-2xl w-full max-w-3xl max-h-[90vh] overflow-y-auto p-6 space-y-5 text-slate-200 shadow-2xl">
        <div className="flex justify-between items-start border-b border-slate-800 pb-3">
          <div>
            <h3 className="text-base font-bold text-white flex items-center gap-2">
              <FileSpreadsheet className="w-5 h-5 text-cyan-400" />
              Import Assay / Occurrence CSV or Excel
            </h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Imported rows are tagged <code>data_source="uploaded"</code>, refit the mine's Kriging/Quantile GBM model, and re-rank candidates.
            </p>
          </div>
          <button onClick={onClose} className="text-slate-400 hover:text-white">
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Template & Sample Downloads */}
        <div className="flex flex-wrap items-center justify-between gap-3 bg-slate-950 border border-slate-800 rounded-xl p-3 text-xs">
          <div className="text-slate-300">
            Need sample data to test? Download the template or Mansar sample assay file:
          </div>
          <div className="flex items-center gap-2">
            <a
              href={api.getIndiaImportTemplateUrl()}
              download
              className="px-2.5 py-1.5 bg-slate-800 hover:bg-slate-700 rounded text-slate-200 flex items-center gap-1.5"
            >
              <Download className="w-3.5 h-3.5" />
              Template CSV
            </a>
            <a
              href={api.getIndiaImportSampleUrl()}
              download
              className="px-2.5 py-1.5 bg-cyan-900/60 hover:bg-cyan-800/80 border border-cyan-700 rounded text-cyan-200 flex items-center gap-1.5"
            >
              <Download className="w-3.5 h-3.5" />
              Sample Assays (Mansar)
            </a>
          </div>
        </div>

        {/* File & Target Mine Selector */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          <div>
            <label className="block font-semibold text-slate-300 mb-1.5">Upload .CSV or .XLSX</label>
            <label className="flex items-center justify-center gap-2 border-2 border-dashed border-slate-700 hover:border-cyan-500 rounded-xl p-4 cursor-pointer bg-slate-950">
              <Upload className="w-4 h-4 text-cyan-400" />
              <span>{file ? file.name : 'Choose CSV / Excel file'}</span>
              <input type="file" accept=".csv,.xlsx,.xls" onChange={handleFileChange} className="hidden" />
            </label>
          </div>

          <div>
            <label className="block font-semibold text-slate-300 mb-1.5">Attach to Mine</label>
            <select
              value={targetMineId}
              onChange={(e) => setTargetMineId(e.target.value)}
              className="w-full bg-slate-950 border border-slate-700 rounded-xl px-3 py-3 text-slate-200 focus:outline-none focus:border-cyan-500"
            >
              <option value="">Auto-match nearest mine by coordinates</option>
              {mines.map((m) => (
                <option key={m.mine_id} value={m.mine_id}>
                  {m.name} ({m.state}) — {m.assay_count} existing assays
                </option>
              ))}
            </select>
          </div>
        </div>

        {error && (
          <div className="bg-red-950/70 border border-red-700 rounded-lg p-3 text-xs text-red-200 flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Column Mapping & Validation Preview */}
        {preview && !commitResult && (
          <div className="space-y-4">
            <div>
              <div className="flex justify-between items-center mb-2">
                <h4 className="text-xs font-bold uppercase tracking-wider text-slate-400">
                  Column Mapping (Auto-Detected)
                </h4>
                {file && (
                  <button
                    onClick={() => runPreview(file, mapping)}
                    className="text-xs text-cyan-400 hover:underline font-semibold"
                  >
                    Re-validate Mapping
                  </button>
                )}
              </div>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs">
                {canonicalFields.map((cf) => (
                  <div key={cf.key} className="bg-slate-950 p-2 rounded border border-slate-800">
                    <span className="text-[10px] text-slate-400 block mb-1">{cf.label}</span>
                    <select
                      value={mapping[cf.key] || ''}
                      onChange={(e) => setMapping((prev) => ({ ...prev, [cf.key]: e.target.value }))}
                      className="w-full bg-slate-900 border border-slate-700 rounded px-1.5 py-1 text-[11px] text-slate-200"
                    >
                      <option value="">(unmapped)</option>
                      {(preview.detected_columns || []).map((col: string) => (
                        <option key={col} value={col}>
                          {col}
                        </option>
                      ))}
                    </select>
                  </div>
                ))}
              </div>
            </div>

            {/* Validation Counters */}
            <div className="grid grid-cols-3 gap-3 text-xs">
              <div className="bg-emerald-950/40 border border-emerald-800/70 rounded-lg p-3">
                <span className="text-slate-400 block text-[11px]">Valid Rows</span>
                <span className="text-xl font-bold text-emerald-400">{preview.summary.valid_count}</span>
              </div>
              <div className="bg-rose-950/40 border border-rose-800/70 rounded-lg p-3">
                <span className="text-slate-400 block text-[11px]">Rejected Rows</span>
                <span className="text-xl font-bold text-rose-400">{preview.summary.rejected_count}</span>
              </div>
              <div className="bg-cyan-950/40 border border-cyan-800/70 rounded-lg p-3">
                <span className="text-slate-400 block text-[11px]">With Mn % Grade</span>
                <span className="text-xl font-bold text-cyan-400">{preview.summary.with_mn_grade}</span>
              </div>
            </div>

            {preview.errors?.length > 0 && (
              <div className="bg-rose-950/40 border border-rose-800/70 rounded-lg p-3 text-xs space-y-1 max-h-32 overflow-y-auto">
                <strong className="text-rose-300 block">Validation Errors:</strong>
                {preview.errors.map((e: any, idx: number) => (
                  <div key={idx} className="text-rose-200">
                    Row {e.row}: {e.error}
                  </div>
                ))}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={onClose}
                className="px-4 py-2 bg-slate-800 hover:bg-slate-700 rounded-lg text-xs font-semibold"
              >
                Cancel
              </button>
              <button
                disabled={!preview.valid || loading}
                onClick={handleCommit}
                className="px-4 py-2 bg-amber-500 hover:bg-amber-400 disabled:opacity-50 text-slate-950 rounded-lg text-xs font-bold"
              >
                {loading ? 'Refitting Grade Model...' : `Commit ${preview.summary.valid_count} Rows & Re-Rank`}
              </button>
            </div>
          </div>
        )}

        {/* Before / After LOOCV Comparison after Commit */}
        {commitResult && (
          <div className="space-y-4">
            <div className="bg-emerald-950/50 border border-emerald-700 rounded-xl p-4 flex items-start gap-3 text-xs">
              <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0 mt-0.5" />
              <div>
                <strong className="text-emerald-300 text-sm block">
                  Imported {commitResult.imported_count} points into {commitResult.mine_id} (`data_source = "uploaded"`)
                </strong>
                <p className="text-slate-300 mt-1">{commitResult.next_point_rationale}</p>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
              <div className="bg-slate-950 border border-slate-800 rounded-lg p-3">
                <span className="text-[10px] uppercase text-slate-400 block">Before Import (LOOCV)</span>
                <strong className="text-slate-200 block mt-1">
                  Method: {commitResult.before_validation?.method || 'none'} ({commitResult.before_validation?.n_assays ?? 0} assays)
                </strong>
                <span className="text-slate-400 block mt-0.5">
                  {commitResult.before_validation?.loocv?.evaluated
                    ? `MAE: ${commitResult.before_validation.loocv.loocv_mae_mn_pct}% | RMSE: ${commitResult.before_validation.loocv.loocv_rmse_mn_pct}%`
                    : 'No prior grade model'}
                </span>
              </div>
              <div className="bg-slate-950 border border-cyan-700 rounded-lg p-3">
                <span className="text-[10px] uppercase text-cyan-400 block">After Import (Refitted LOOCV)</span>
                <strong className="text-white block mt-1">
                  Method: {commitResult.after_validation?.method} ({commitResult.after_validation?.n_assays} assays)
                </strong>
                <span className="text-emerald-400 font-mono block mt-0.5">
                  {commitResult.after_validation?.loocv?.evaluated
                    ? `MAE: ${commitResult.after_validation.loocv.loocv_mae_mn_pct}% | RMSE: ${commitResult.after_validation.loocv.loocv_rmse_mn_pct}% | Coverage: ${commitResult.after_validation.loocv.p10_p90_coverage_pct}%`
                    : 'Assays saved (need >=5 for LOOCV error metrics)'}
                </span>
              </div>
            </div>

            <div className="flex justify-end">
              <button
                onClick={() => onCommitted(commitResult.mine_id)}
                className="px-4 py-2 bg-amber-500 hover:bg-amber-400 text-slate-950 rounded-lg text-xs font-bold"
              >
                Fly to Updated Next Best Point
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
