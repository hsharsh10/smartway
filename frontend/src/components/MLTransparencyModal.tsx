import React, { useEffect, useState } from "react";
import { X, BarChart2, Info } from "lucide-react";
import { useMobilityStore } from "../store/mobilityStore";
import { getMLMetrics } from "../api/client";
import { MLModelMetrics } from "../types";

export const MLTransparencyModal: React.FC = () => {
  const { showMetricsModal, setShowMetricsModal } = useMobilityStore();
  const [metrics, setMetrics] = useState<Record<string, MLModelMetrics>>({});
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (showMetricsModal) {
      setLoading(true);
      getMLMetrics()
        .then((data) => {
          setMetrics(data);
          setLoading(false);
        })
        .catch(() => {
          setMetrics({});
          setLoading(false);
        });
    }
  }, [showMetricsModal]);

  if (!showMetricsModal) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
      <div className="bg-white border border-slate-200 rounded-3xl w-full max-w-2xl overflow-hidden flex flex-col shadow-2xl">
        {/* Header */}
        <div className="p-5 border-b border-slate-100 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-teal-50 text-teal-700 flex items-center justify-center">
              <BarChart2 className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 m-0">Fare Calibration & Accuracy</h2>
              <p className="text-xs text-slate-500 m-0">Verification against Delhi NCR ground-truth transit slabs</p>
            </div>
          </div>
          <button
            onClick={() => setShowMetricsModal(false)}
            className="p-2 rounded-full text-slate-400 hover:text-slate-600 hover:bg-slate-100 transition cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Body */}
        <div className="p-5 overflow-y-auto space-y-4 text-xs">
          <div className="p-3.5 rounded-2xl bg-teal-50/70 border border-teal-200/70 space-y-1">
            <div className="font-semibold text-teal-900 flex items-center gap-1.5">
              <Info className="w-4 h-4 text-teal-700" />
              Transparent Pricing Logic
            </div>
            <p className="text-teal-800 text-[11px] leading-relaxed m-0">
              Metrics are shown only when supplied by the backend for trusted models. Provider fares may otherwise be indicative estimates.
            </p>
          </div>

          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 pt-1 m-0">
            Delhi NCR Category Error Benchmarks
          </h3>

          {loading ? (
            <div className="text-center py-6 text-slate-400">Loading model telemetry...</div>
          ) : Object.keys(metrics).length === 0 ? (
            <div className="text-center py-6 text-slate-500">Model accuracy metrics are currently unavailable.</div>
          ) : (
            <div className="border border-slate-200 rounded-2xl overflow-hidden">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-[11px] text-slate-500">
                    <th className="p-3 font-semibold">Transit Category</th>
                    <th className="p-3 font-semibold">Mean Error</th>
                    <th className="p-3 font-semibold">Median Error</th>
                    <th className="p-3 font-semibold">Max Spread</th>
                    <th className="p-3 font-semibold">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {Object.entries(metrics).map(([key, val]) => (
                    <tr key={key} className="hover:bg-slate-50/60 transition">
                      <td className="p-3 font-semibold text-slate-800 capitalize">
                        {key.replace("_", " ")}
                      </td>
                      <td className="p-3 font-mono text-slate-600">₹{val.mae.toFixed(1)}</td>
                      <td className="p-3 font-mono text-teal-700 font-bold">₹{val.mdae.toFixed(1)}</td>
                      <td className="p-3 font-mono text-slate-500">₹{val.e90.toFixed(1)}</td>
                      <td className="p-3">
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 text-[10px] font-semibold border border-emerald-200">
                          Trusted validation metrics
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="p-4 border-t border-slate-100 bg-slate-50 flex justify-end">
          <button
            onClick={() => setShowMetricsModal(false)}
            className="px-5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-white font-semibold text-xs transition cursor-pointer"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
};
