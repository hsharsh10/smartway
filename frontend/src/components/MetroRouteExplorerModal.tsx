import React, { useEffect, useState } from "react";
import {
  Bus,
  Clock,
  Layers,
  Loader2,
  Map as MapIcon,
  Search,
  Shuffle,
  Train,
  X,
} from "lucide-react";
import { getMetroRouteDetail, getMetroRoutes } from "../api/client";
import { useMobilityStore } from "../store/mobilityStore";
import { MetroLineDetail, MetroLineSummary } from "../types";

const QUICK_LINE_CHIPS: { label: string; query: string; color: string }[] = [
  { label: "Red", query: "Red", color: "#EF4444" },
  { label: "Yellow", query: "Yellow", color: "#EAB308" },
  { label: "Blue", query: "Blue", color: "#2563EB" },
  { label: "Green", query: "Green", color: "#16A34A" },
  { label: "Violet", query: "Violet", color: "#7C3AED" },
  { label: "Pink", query: "Pink", color: "#EC4899" },
  { label: "Magenta", query: "Magenta", color: "#DB2777" },
  { label: "Grey", query: "Grey", color: "#64748B" },
  { label: "Airport Exp", query: "Airport Express", color: "#F97316" },
  { label: "Aqua", query: "Aqua", color: "#06B6D4" },
  { label: "Rapid", query: "Rapid Metro", color: "#0EA5E9" },
];

export const MetroRouteExplorerModal: React.FC = () => {
  const {
    showMetroExplorerModal,
    setShowMetroExplorerModal,
    metroExplorerQuery,
    setSelectedMetroLineDetail,
    setShowMetroNetworkMap,
    setActiveView,
    openBusRouteExplorer,
  } = useMobilityStore();

  const [query, setQuery] = useState("");
  const [lines, setLines] = useState<MetroLineSummary[]>([]);
  const [listLoading, setListLoading] = useState(false);
  const [selectedLineName, setSelectedLineName] = useState<string | null>(null);
  const [detail, setDetail] = useState<MetroLineDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!showMetroExplorerModal) return;
    const syncTimer = setTimeout(() => {
      setQuery(metroExplorerQuery || "");
    }, 0);
    return () => clearTimeout(syncTimer);
  }, [showMetroExplorerModal, metroExplorerQuery]);

  useEffect(() => {
    if (!showMetroExplorerModal) return;
    let cancelled = false;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      setListLoading(true);
      setError(null);
      getMetroRoutes(query.trim() || undefined, controller.signal)
        .then((items) => {
          if (cancelled) return;
          setLines(items);
          setListLoading(false);
          if (items.length > 0) {
            const qLower = query.trim().toLowerCase();
            const exact = items.find(
              (r) =>
                r.line_name.toLowerCase() === qLower ||
                r.line_code.toLowerCase() === qLower ||
                r.display_name.toLowerCase() === qLower
            );
            setSelectedLineName((prev) =>
              exact
                ? exact.line_name
                : prev && items.some((r) => r.line_name === prev)
                ? prev
                : items[0].line_name
            );
          } else {
            setSelectedLineName(null);
            setDetail(null);
          }
        })
        .catch((err) => {
          if (cancelled || err?.code === "ERR_CANCELED" || controller.signal.aborted) return;
          setError("Could not load Metro lines. Ensure backend is running.");
          setListLoading(false);
        });
    }, 150);
    return () => {
      cancelled = true;
      controller.abort();
      clearTimeout(timer);
    };
  }, [showMetroExplorerModal, query]);

  useEffect(() => {
    if (!showMetroExplorerModal || !selectedLineName) return;
    let cancelled = false;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      setDetailLoading(true);
      getMetroRouteDetail(selectedLineName, controller.signal)
        .then((res) => {
          if (!cancelled) {
            setDetail(res);
            setDetailLoading(false);
          }
        })
        .catch((err) => {
          if (cancelled || err?.code === "ERR_CANCELED" || controller.signal.aborted) return;
          setDetail(null);
          setDetailLoading(false);
        });
    }, 0);
    return () => {
      cancelled = true;
      controller.abort();
      clearTimeout(timer);
    };
  }, [showMetroExplorerModal, selectedLineName]);

  if (!showMetroExplorerModal) return null;

  const handleViewLineOnMap = () => {
    if (!detail) return;
    setSelectedMetroLineDetail(detail);
    setShowMetroExplorerModal(false);
    setActiveView("map");
  };

  const handleViewFullNetworkMap = () => {
    setShowMetroNetworkMap(true);
    setShowMetroExplorerModal(false);
    setActiveView("map");
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-5 bg-slate-900/45 backdrop-blur-xs">
      <div className="bg-white border border-slate-200 rounded-3xl w-full max-w-5xl max-h-[90vh] overflow-hidden flex flex-col shadow-2xl">
        {/* Header */}
        <div className="p-4 sm:p-5 border-b border-slate-100 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center border border-blue-200/70">
              <Train className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-base sm:text-lg font-bold text-slate-900 m-0">
                  Delhi Metro Route &amp; Network Explorer
                </h2>
                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 border border-blue-200">
                  DMRC + NCR Network
                </span>
              </div>
              <p className="text-xs text-slate-500 m-0">
                Search Metro lines, station sequences, line interchanges &amp; open the full interactive Delhi NCR Metro map
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleViewFullNetworkMap}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold shadow-xs transition cursor-pointer"
            >
              <Layers className="w-3.5 h-3.5" />
              <span>Full Metro Map (All Lines)</span>
            </button>
            <button
              type="button"
              onClick={() => setShowMetroExplorerModal(false)}
              className="p-2 rounded-full text-slate-400 hover:text-slate-600 hover:bg-slate-100 transition cursor-pointer"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Search & Quick Line Chips */}
        <div className="px-4 sm:px-5 py-3 bg-slate-50 border-b border-slate-200/80 space-y-2.5">
          <div className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search Metro line (Red, Yellow, Blue, Pink) or station (Civil Lines, Rohini West, Rajiv Chowk)..."
              className="w-full bg-white border border-slate-200 rounded-xl pl-10 pr-4 py-2 text-xs sm:text-sm text-slate-800 focus:outline-none focus:border-blue-600"
            />
          </div>
          <div className="flex items-center gap-1.5 flex-wrap">
            <button
              type="button"
              onClick={() => setQuery("")}
              className={`px-2.5 py-1 rounded-lg text-xs font-semibold border transition cursor-pointer ${
                query.trim() === ""
                  ? "bg-slate-900 text-white border-slate-900"
                  : "bg-white text-slate-700 border-slate-200 hover:border-slate-300"
              }`}
            >
              All Lines
            </button>
            {QUICK_LINE_CHIPS.map((chip) => {
              const active = query.trim().toLowerCase() === chip.query.toLowerCase();
              return (
                <button
                  key={chip.query}
                  type="button"
                  onClick={() => setQuery(chip.query)}
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold border transition cursor-pointer ${
                    active
                      ? "bg-slate-900 text-white border-slate-900"
                      : "bg-white text-slate-700 border-slate-200 hover:border-slate-300"
                  }`}
                >
                  <span
                    className="w-2.5 h-2.5 rounded-full shrink-0"
                    style={{ backgroundColor: chip.color }}
                  />
                  <span>{chip.label}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-hidden grid grid-cols-1 md:grid-cols-12">
          {/* Line List */}
          <div className="md:col-span-4 border-b md:border-b-0 md:border-r border-slate-200 overflow-y-auto max-h-56 md:max-h-full p-3 space-y-2 bg-slate-50/40">
            {listLoading ? (
              <div className="flex items-center justify-center py-8 text-slate-400 text-xs gap-2">
                <Loader2 className="w-4 h-4 animate-spin" />
                Loading Metro lines...
              </div>
            ) : error ? (
              <div className="text-xs text-rose-600 p-3">{error}</div>
            ) : lines.length === 0 ? (
              <div className="text-xs text-slate-500 p-4 text-center">
                No Metro lines or stations matched &ldquo;{query}&rdquo;.
              </div>
            ) : (
              lines.map((line) => {
                const active = selectedLineName === line.line_name;
                return (
                  <button
                    key={line.line_name}
                    type="button"
                    onClick={() => setSelectedLineName(line.line_name)}
                    className={`w-full text-left p-3 rounded-2xl border transition cursor-pointer space-y-1 ${
                      active
                        ? "bg-white border-blue-600 ring-2 ring-blue-600/15 shadow-xs"
                        : "bg-white border-slate-200/80 hover:border-slate-300"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className="px-2 py-0.5 rounded-md text-white text-[11px] font-bold"
                        style={{ backgroundColor: line.color }}
                      >
                        Line {line.line_code} · {line.line_name}
                      </span>
                      <span className="text-[10px] font-medium text-slate-500">
                        {line.station_count} stns · {line.total_distance_km} km
                      </span>
                    </div>
                    <div className="text-xs font-semibold text-slate-900 line-clamp-2">
                      {line.corridor_label}
                    </div>
                    <div className="flex items-center gap-2 text-[10px] text-slate-500 flex-wrap">
                      <span>{line.operator}</span>
                      <span>• {line.frequency_min}</span>
                      {line.interchange_count > 0 && (
                        <span className="text-blue-700 font-medium">
                          • {line.interchange_count} interchanges
                        </span>
                      )}
                    </div>
                    {line.matched_stations && line.matched_stations.length > 0 && (
                      <div className="text-[10px] text-emerald-700 font-medium pt-0.5">
                        Matches: {line.matched_stations.join(", ")}
                      </div>
                    )}
                  </button>
                );
              })
            )}
          </div>

          {/* Line Detail */}
          <div className="md:col-span-8 overflow-y-auto p-4 sm:p-5 space-y-4">
            {detailLoading ? (
              <div className="flex items-center justify-center py-16 text-slate-400 text-xs gap-2">
                <Loader2 className="w-5 h-5 animate-spin text-blue-600" />
                Loading Metro stations &amp; interchanges...
              </div>
            ) : !detail ? (
              <div className="text-center py-16 text-xs text-slate-400">
                Select a Metro line on the left to inspect all stations and interchanges.
              </div>
            ) : (
              <>
                {/* Summary Header */}
                <div className="flex flex-wrap items-start justify-between gap-3 pb-3 border-b border-slate-100">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span
                        className="px-2.5 py-1 rounded-lg text-white text-sm font-extrabold"
                        style={{ backgroundColor: detail.color }}
                      >
                        Line {detail.line_code} · {detail.display_name}
                      </span>
                      <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-200">
                        {detail.operator}
                      </span>
                      <span className="text-xs font-medium px-2 py-0.5 rounded-full bg-blue-50 text-blue-800 border border-blue-200">
                        Every {detail.frequency_min}
                      </span>
                    </div>
                    <h3 className="text-base font-bold text-slate-900 m-0">
                      {detail.corridor_label}
                    </h3>
                    <div className="flex items-center gap-3 text-xs text-slate-500 flex-wrap">
                      <span>{detail.stations.length} stations</span>
                      <span>•</span>
                      <span>{detail.total_distance_km} km</span>
                      <span>•</span>
                      <span className="inline-flex items-center gap-1">
                        <Clock className="w-3.5 h-3.5" />~{detail.estimated_end_to_end_min} min end-to-end
                      </span>
                    </div>
                  </div>

                  <button
                    type="button"
                    onClick={handleViewLineOnMap}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-white text-xs font-semibold shadow-xs transition cursor-pointer hover:opacity-95"
                    style={{ backgroundColor: detail.color }}
                  >
                    <MapIcon className="w-3.5 h-3.5" />
                    <span>Show Line on Map</span>
                  </button>
                </div>

                {/* Fare Slabs */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-[11px]">
                  <div className="p-3 rounded-2xl bg-slate-50 border border-slate-200/80 space-y-1">
                    <div className="font-bold text-slate-800">Metro Ticket Slabs</div>
                    <div className="text-slate-600">{detail.fares.standard_slabs}</div>
                    <div className="text-slate-500">{detail.fares.pass_note}</div>
                  </div>
                  <div className="p-3 rounded-2xl bg-blue-50/70 border border-blue-200/80 space-y-1">
                    <div className="font-bold text-blue-900">Smart Card &amp; Off-Peak Savings</div>
                    <div className="text-blue-800">{detail.fares.smart_card}</div>
                    <div className="text-blue-800">{detail.fares.off_peak}</div>
                  </div>
                </div>

                {/* Station Sequence Timeline */}
                <div className="space-y-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500 m-0">
                    Station-by-Station Sequence ({detail.stations.length} Stations)
                  </h4>
                  <div className="relative pl-6 space-y-2.5">
                    <div
                      className="absolute left-2.5 top-3 bottom-3 w-0.5 opacity-40"
                      style={{ backgroundColor: detail.color }}
                    />
                    {detail.stations.map((station) => {
                      const hasInterchange =
                        station.interchanges.length > 0 ||
                        (station.walkway_interchanges?.length ?? 0) > 0;
                      const isMatch =
                        query.trim().length >= 2 &&
                        station.name.toLowerCase().includes(query.trim().toLowerCase());
                      return (
                        <div key={`${station.sequence}-${station.name}`} className="relative">
                          <div
                            className="absolute -left-6 top-1.5 w-5 h-5 rounded-full flex items-center justify-center text-[10px] font-bold border-2 border-white shadow-2xs"
                            style={
                              station.is_terminal || hasInterchange
                                ? { backgroundColor: detail.color, color: "#ffffff" }
                                : {
                                    backgroundColor: "#ffffff",
                                    color: detail.color,
                                    boxShadow: `0 0 0 1px ${detail.color}`,
                                  }
                            }
                          >
                            {station.sequence}
                          </div>
                          <div
                            className={`p-2.5 rounded-xl border flex flex-wrap items-center justify-between gap-2 ${
                              isMatch
                                ? "bg-blue-50/80 border-blue-300"
                                : "bg-slate-50/90 border-slate-200/80"
                            }`}
                          >
                            <div className="space-y-1">
                              <div className="text-xs font-semibold text-slate-900 flex items-center gap-1.5 flex-wrap">
                                <span>{station.name}</span>
                                {station.is_terminal && (
                                  <span
                                    className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded text-white"
                                    style={{ backgroundColor: detail.color }}
                                  >
                                    Terminal
                                  </span>
                                )}
                                {hasInterchange && (
                                  <span className="inline-flex items-center gap-0.5 text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-amber-100 text-amber-800">
                                    <Shuffle className="w-2.5 h-2.5" />
                                    Interchange
                                  </span>
                                )}
                              </div>

                              {(station.interchanges.length > 0 ||
                                (station.walkway_interchanges?.length ?? 0) > 0) && (
                                <div className="flex items-center gap-1.5 flex-wrap">
                                  <span className="text-[11px] font-medium text-slate-600 inline-flex items-center gap-1">
                                    <Train className="w-3 h-3 shrink-0 text-slate-500" />
                                    Change to:
                                  </span>
                                  {station.interchanges.map((target) => (
                                    <button
                                      key={target.line_name}
                                      type="button"
                                      onClick={() => setSelectedLineName(target.line_name)}
                                      className="px-2 py-0.5 rounded-md text-white text-[10px] font-bold hover:opacity-90 transition cursor-pointer"
                                      style={{ backgroundColor: target.color }}
                                      title={`Switch to ${target.display_name}`}
                                    >
                                      Line {target.line_code} · {target.line_name}
                                    </button>
                                  ))}
                                  {station.walkway_interchanges?.map((w) => (
                                    <button
                                      key={`${w.line_name}-${w.station_name}`}
                                      type="button"
                                      onClick={() => setSelectedLineName(w.line_name)}
                                      className="px-2 py-0.5 rounded-md text-[10px] font-bold border bg-white hover:bg-slate-50 transition cursor-pointer"
                                      style={{ borderColor: w.color, color: w.color }}
                                      title={`Walkway transfer to ${w.station_name} (${w.display_name})`}
                                    >
                                      Walkway → {w.line_name} ({w.station_name})
                                    </button>
                                  ))}
                                </div>
                              )}

                              {station.nearby_bus_routes && station.nearby_bus_routes.length > 0 && (
                                <div className="flex items-center gap-1 flex-wrap">
                                  <span className="text-[10px] text-slate-500 inline-flex items-center gap-1">
                                    <Bus className="w-3 h-3 shrink-0 text-rose-600" />
                                    Nearby DTC Buses:
                                  </span>
                                  {station.nearby_bus_routes.map((busNo) => (
                                    <button
                                      key={busNo}
                                      type="button"
                                      onClick={() => {
                                        setShowMetroExplorerModal(false);
                                        openBusRouteExplorer(busNo);
                                      }}
                                      className="px-1.5 py-0.5 rounded bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 text-[10px] font-bold transition cursor-pointer"
                                      title={`Open Bus ${busNo} in Bus Route Explorer`}
                                    >
                                      {busNo}
                                    </button>
                                  ))}
                                </div>
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
