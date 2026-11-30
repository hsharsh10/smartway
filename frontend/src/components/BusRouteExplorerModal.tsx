import React, { useEffect, useState } from "react";
import {
  Bus,
  Clock,
  Loader2,
  Map as MapIcon,
  Radio,
  Search,
  Train,
  X,
} from "lucide-react";
import { getBusRouteDetail, getBusRoutes } from "../api/client";
import { useMobilityStore } from "../store/mobilityStore";
import { BusRouteDetail, BusRouteSummary } from "../types";

export const BusRouteExplorerModal: React.FC = () => {
  const {
    showBusExplorerModal,
    setShowBusExplorerModal,
    busExplorerQuery,
    setSelectedBusRouteDetail,
    setActiveView,
  } = useMobilityStore();

  const [query, setQuery] = useState("");
  const [routes, setRoutes] = useState<BusRouteSummary[]>([]);
  const [listLoading, setListLoading] = useState(false);
  const [selectedNumber, setSelectedNumber] = useState<string | null>(null);
  const [detail, setDetail] = useState<BusRouteDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (showBusExplorerModal) {
      setQuery(busExplorerQuery || "");
    }
  }, [showBusExplorerModal, busExplorerQuery]);

  useEffect(() => {
    if (!showBusExplorerModal) return;
    let cancelled = false;
    const controller = new AbortController();
    setListLoading(true);
    setError(null);
    const timer = setTimeout(() => {
      getBusRoutes(query.trim() || undefined, controller.signal)
        .then((items) => {
          if (cancelled) return;
          setRoutes(items);
          setListLoading(false);
          if (items.length > 0) {
            const exact = items.find(
              (r) => r.route_number.toLowerCase() === query.trim().toLowerCase()
            );
            setSelectedNumber((prev) =>
              exact ? exact.route_number : prev && items.some((r) => r.route_number === prev) ? prev : items[0].route_number
            );
          } else {
            setSelectedNumber(null);
            setDetail(null);
          }
        })
        .catch((err) => {
          if (cancelled || err?.code === "ERR_CANCELED" || controller.signal.aborted) return;
          setError("Could not load bus routes. Ensure backend is running.");
          setListLoading(false);
        });
    }, 180);
    return () => {
      cancelled = true;
      controller.abort();
      clearTimeout(timer);
    };
  }, [showBusExplorerModal, query]);

  useEffect(() => {
    if (!showBusExplorerModal || !selectedNumber) return;
    let cancelled = false;
    const controller = new AbortController();
    setDetailLoading(true);
    getBusRouteDetail(selectedNumber, controller.signal)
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
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [showBusExplorerModal, selectedNumber]);

  if (!showBusExplorerModal) return null;

  const handleViewOnMap = () => {
    if (!detail) return;
    setSelectedBusRouteDetail(detail);
    setShowBusExplorerModal(false);
    setActiveView("map");
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-5 bg-slate-900/45 backdrop-blur-xs">
      <div className="bg-white border border-slate-200 rounded-3xl w-full max-w-5xl max-h-[90vh] overflow-hidden flex flex-col shadow-2xl">
        {/* Header */}
        <div className="p-4 sm:p-5 border-b border-slate-100 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-rose-50 text-rose-600 flex items-center justify-center border border-rose-200/70">
              <Bus className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base sm:text-lg font-bold text-slate-900 m-0">
                  Delhi Bus Route Explorer
                </h2>
                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">
                  BusPe + One Delhi View
                </span>
              </div>
              <p className="text-xs text-slate-500 m-0">
                Search DTC &amp; Cluster bus numbers, stop sequences, bus interchanges &amp; live GPS buses
              </p>
            </div>
          </div>
          <button
            onClick={() => setShowBusExplorerModal(false)}
            className="p-2 rounded-full text-slate-400 hover:text-slate-600 hover:bg-slate-100 transition cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Search bar */}
        <div className="px-4 sm:px-5 py-3 bg-slate-50 border-b border-slate-200/80 flex flex-wrap items-center gap-2.5">
          <div className="relative flex-1 min-w-[220px]">
            <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search bus no. (505, 534, 522, 724) or stop (AIIMS, Hauz Khas, Kashmere Gate)..."
              className="w-full bg-white border border-slate-200 rounded-xl pl-10 pr-4 py-2 text-xs sm:text-sm text-slate-800 focus:outline-none focus:border-teal-600"
            />
          </div>
          <div className="flex items-center gap-1.5 flex-wrap">
            {["505", "534", "522", "724", "100", "901"].map((tag) => (
              <button
                key={tag}
                onClick={() => setQuery(tag)}
                className={`px-2.5 py-1 rounded-lg text-xs font-semibold border transition cursor-pointer ${
                  query.trim() === tag
                    ? "bg-rose-600 text-white border-rose-600"
                    : "bg-white text-slate-700 border-slate-200 hover:border-slate-300"
                }`}
              >
                {tag}
              </button>
            ))}
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-hidden grid grid-cols-1 md:grid-cols-12">
          {/* Route List */}
          <div className="md:col-span-4 border-b md:border-b-0 md:border-r border-slate-200 overflow-y-auto max-h-56 md:max-h-full p-3 space-y-2 bg-slate-50/40">
            {listLoading ? (
              <div className="flex items-center justify-center py-8 text-slate-400 text-xs gap-2">
                <Loader2 className="w-4 h-4 animate-spin" />
                Loading routes...
              </div>
            ) : error ? (
              <div className="text-xs text-rose-600 p-3">{error}</div>
            ) : routes.length === 0 ? (
              <div className="text-xs text-slate-500 p-4 text-center">
                No matching bus routes found for &ldquo;{query}&rdquo;.
              </div>
            ) : (
              routes.map((r) => {
                const active = selectedNumber === r.route_number;
                return (
                  <button
                    key={r.route_number}
                    onClick={() => setSelectedNumber(r.route_number)}
                    className={`w-full text-left p-3 rounded-2xl border transition cursor-pointer space-y-1 ${
                      active
                        ? "bg-white border-teal-600 ring-2 ring-teal-600/15 shadow-xs"
                        : "bg-white border-slate-200/80 hover:border-slate-300"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="px-2 py-0.5 rounded-md bg-rose-600 text-white text-xs font-bold">
                        {r.route_number}
                      </span>
                      <span className="text-[10px] font-medium text-slate-500">
                        {r.stop_count} stops · {r.frequency_min}
                      </span>
                    </div>
                    <div className="text-xs font-semibold text-slate-900 line-clamp-2">
                      {r.name}
                    </div>
                    <div className="flex items-center gap-2 text-[10px] text-slate-500 flex-wrap">
                      <span>{r.operator}</span>
                      {(r.bus_connections ?? 0) > 0 && (
                        <span className="text-rose-700 font-medium">
                          • {r.bus_connections} Bus interchanges
                        </span>
                      )}
                      {r.metro_connections > 0 && (
                        <span className="text-slate-500">
                          • {r.metro_connections} Metro nearby
                        </span>
                      )}
                    </div>
                  </button>
                );
              })
            )}
          </div>

          {/* Route Detail */}
          <div className="md:col-span-8 overflow-y-auto p-4 sm:p-5 space-y-4">
            {detailLoading ? (
              <div className="flex items-center justify-center py-16 text-slate-400 text-xs gap-2">
                <Loader2 className="w-5 h-5 animate-spin text-teal-700" />
                Loading stop sequence &amp; live OTD buses...
              </div>
            ) : !detail ? (
              <div className="text-center py-16 text-xs text-slate-400">
                Select a DTC / Cluster bus route on the left to inspect stops and live vehicles.
              </div>
            ) : (
              <>
                {/* Route Summary Header */}
                <div className="flex flex-wrap items-start justify-between gap-3 pb-3 border-b border-slate-100">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="px-2.5 py-1 rounded-lg bg-rose-600 text-white text-sm font-extrabold">
                        Bus {detail.route_number}
                      </span>
                      <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-200">
                        {detail.operator}
                      </span>
                      <span className="text-xs font-medium px-2 py-0.5 rounded-full bg-teal-50 text-teal-800 border border-teal-200">
                        {detail.service_type}
                      </span>
                    </div>
                    <h3 className="text-base font-bold text-slate-900 m-0">
                      {detail.name}
                    </h3>
                    <div className="flex items-center gap-3 text-xs text-slate-500 flex-wrap">
                      <span>{detail.stops.length} stops</span>
                      <span>•</span>
                      <span>{detail.total_distance_km} km</span>
                      <span>•</span>
                      <span className="inline-flex items-center gap-1">
                        <Clock className="w-3.5 h-3.5" />~{detail.estimated_end_to_end_min} min end-to-end
                      </span>
                      <span>•</span>
                      <span>Every {detail.frequency_min}</span>
                    </div>
                  </div>

                  <button
                    onClick={handleViewOnMap}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold shadow-xs transition cursor-pointer"
                  >
                    <MapIcon className="w-3.5 h-3.5" />
                    <span>Show Bus Route on Map</span>
                  </button>
                </div>

                {/* One Delhi / DTC Fare Slabs */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-[11px]">
                  <div className="p-3 rounded-2xl bg-slate-50 border border-slate-200/80 space-y-1">
                    <div className="font-bold text-slate-800">DTC / Cluster Ticket Slabs</div>
                    <div className="text-slate-600">Non-AC: {detail.fares.non_ac_slabs}</div>
                    <div className="text-slate-600">AC Low-Floor: {detail.fares.ac_slabs}</div>
                  </div>
                  <div className="p-3 rounded-2xl bg-emerald-50/70 border border-emerald-200/80 space-y-1">
                    <div className="font-bold text-emerald-900">One Delhi &amp; Pass Savings</div>
                    <div className="text-emerald-800">{detail.fares.one_delhi_qr}</div>
                    <div className="text-emerald-800">{detail.fares.pink_pass}</div>
                  </div>
                </div>

                {/* Live Buses along Route */}
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500 m-0 flex items-center gap-1.5">
                      <Radio className="w-3.5 h-3.5 text-emerald-600" />
                      <span>Live Buses Near This Corridor ({detail.live_buses.length})</span>
                    </h4>
                    <span className="text-[10px] text-slate-400">
                      Delhi OTD GTFS-RT (stale &gt;3m filtered)
                    </span>
                  </div>

                  {detail.live_buses.length === 0 ? (
                    <div className="text-xs text-slate-500 bg-slate-50 border border-slate-200/80 rounded-xl p-3">
                      No live bus GPS pings matched within 1.5 km of these stops right now.
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      {detail.live_buses.slice(0, 6).map((b) => {
                        const isCluster = b.operator_type === "CLUSTER";
                        return (
                          <div
                            key={b.vehicle_id}
                            className="p-2.5 rounded-xl border border-slate-200 bg-white flex items-center justify-between gap-2 text-xs"
                          >
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5">
                                <span
                                  className={`w-2 h-2 rounded-full shrink-0 ${
                                    isCluster ? "bg-orange-500" : "bg-emerald-500"
                                  }`}
                                />
                                <span className="font-bold text-slate-900 font-mono truncate">
                                  {b.vehicle_id}
                                </span>
                                <span
                                  className={`text-[10px] px-1.5 py-0.5 rounded font-semibold ${
                                    isCluster
                                      ? "bg-orange-50 text-orange-700"
                                      : "bg-emerald-50 text-emerald-700"
                                  }`}
                                >
                                  {b.operator_type === "DTC_EV" ? "DTC EV" : isCluster ? "Cluster" : "DTC"}
                                </span>
                              </div>
                              <div className="text-[11px] text-slate-500 truncate mt-0.5">
                                Near {b.nearest_stop_name || "corridor"} · {b.speed_kmh} km/h
                              </div>
                            </div>
                            <div className="text-right shrink-0">
                              <div className="font-bold text-teal-700">~{b.eta_minutes}m</div>
                              <div className="text-[10px] text-slate-400">
                                {b.distance_meters}m
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>

                {/* BusPe-Style Stop Sequence Timeline */}
                <div className="space-y-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500 m-0">
                    Stop-by-Stop Sequence ({detail.stops.length} Stops)
                  </h4>
                  <div className="relative pl-6 space-y-2.5 before:absolute before:left-2.5 before:top-3 before:bottom-3 before:w-0.5 before:bg-rose-200">
                    {detail.stops.map((stop, idx) => {
                      const busesAtStop = detail.live_buses.filter(
                        (b) => b.nearest_stop_index === idx
                      );
                      return (
                        <div key={`${stop.sequence}-${stop.name}`} className="relative">
                          <div
                            className={`absolute -left-6 top-1.5 w-5 h-5 rounded-full flex items-center justify-center text-[10px] font-bold border-2 border-white shadow-2xs ${
                              stop.is_terminal
                                ? "bg-rose-600 text-white"
                                : "bg-white text-rose-700 ring-1 ring-rose-300"
                            }`}
                          >
                            {stop.sequence}
                          </div>
                          <div className="p-2.5 rounded-xl bg-slate-50/90 border border-slate-200/80 flex flex-wrap items-center justify-between gap-2">
                            <div>
                              <div className="text-xs font-semibold text-slate-900 flex items-center gap-1.5">
                                <span>{stop.name}</span>
                                {stop.is_terminal && (
                                  <span className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-rose-100 text-rose-800">
                                    Terminal
                                  </span>
                                )}
                              </div>
                              {stop.bus_interchanges && stop.bus_interchanges.length > 0 && (
                                <div className="flex items-center gap-1 flex-wrap mt-1">
                                  <span className="text-[11px] font-medium text-rose-700 inline-flex items-center gap-1">
                                    <Bus className="w-3 h-3 shrink-0" />
                                    Bus Interchange:
                                  </span>
                                  {stop.bus_interchanges.map((busNo) => (
                                    <button
                                      key={busNo}
                                      type="button"
                                      onClick={() => setSelectedNumber(busNo)}
                                      className="px-1.5 py-0.5 rounded bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 text-[10px] font-bold transition cursor-pointer"
                                      title={`Switch to Bus ${busNo}`}
                                    >
                                      {busNo}
                                    </button>
                                  ))}
                                </div>
                              )}
                              {stop.metro_interchange && (
                                <div className="text-[10px] text-slate-500 flex items-center gap-1 mt-0.5">
                                  <Train className="w-3 h-3 shrink-0 text-blue-600" />
                                  <span>Nearby Metro: {stop.metro_interchange}</span>
                                </div>
                              )}
                            </div>

                            {busesAtStop.length > 0 && (
                              <div className="flex items-center gap-1 flex-wrap">
                                {busesAtStop.slice(0, 2).map((b) => (
                                  <span
                                    key={b.vehicle_id}
                                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 text-[10px] font-semibold"
                                  >
                                    🟢 {b.vehicle_id} (~{b.eta_minutes}m)
                                  </span>
                                ))}
                              </div>
                            )}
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
