import React, { useState } from "react";
import {
  Car,
  Train,
  Footprints,
  Bike,
  ChevronDown,
  ChevronUp,
  Shuffle,
  ShieldCheck,
  MapPin,
  CheckCircle2,
  Navigation,
  ArrowRight,
  Info,
  AlertTriangle,
  Activity,
  Bus,
} from "lucide-react";
import { RouteOption, RouteLeg, ModeType } from "../types";
import { useMobilityStore } from "../store/mobilityStore";
import { confidenceLabel, fareLabel, hasFareBand, isEstimatedFare } from "../utils/pricingTransparency";

interface Props {
  route: RouteOption;
  isSelected: boolean;
  onSelect: () => void;
  onOpenDetails?: () => void;
  departureTime?: string;
}

export const RouteCard: React.FC<Props> = React.memo(({
  route,
  isSelected,
  onSelect,
  onOpenDetails,
  departureTime = "12:39",
}) => {
  const [isBreakdownOpen, setIsBreakdownOpen] = useState(false);
  const openBusRouteExplorer = useMobilityStore((s) => s.openBusRouteExplorer);
  const openMetroRouteExplorer = useMobilityStore((s) => s.openMetroRouteExplorer);

  // Helper for mode icons
  const getModeIcon = (mode: ModeType) => {
    switch (mode) {
      case "METRO":
      case "BUS":
        return Train;
      case "CAB":
      case "AUTO":
        return Car;
      case "BIKE":
        return Bike;
      case "WALK":
      default:
        return Footprints;
    }
  };

  // Helper for mode line color according to specification
  const getModeColor = (mode: ModeType, customColor?: string) => {
    if (customColor) return customColor;
    switch (mode) {
      case "METRO":
        return "#2563EB"; // Blue solid
      case "CAB":
      case "AUTO":
        return "#0D9488"; // Teal solid
      case "BIKE":
        return "#9333EA"; // Purple solid
      case "WALK":
        return "#EA580C"; // Orange dashed
      case "BUS":
        return "#DC2626"; // Red solid
      default:
        return "#0D9488";
    }
  };

  // Unified legs array strictly from route data
  const legs: RouteLeg[] =
    route.legs && route.legs.length > 0 ? route.legs : route.segments || [];

  // Compute departure and arrival times
  const computeDepartureArrival = () => {
    if (route.departure_time && route.arrival_time) {
      return {
        departs: route.departure_time,
        arrives: route.arrival_time,
      };
    }
    try {
      const parts = departureTime.split(":");
      const h = parseInt(parts[0], 10) || 12;
      const m = parseInt(parts[1], 10) || 39;
      const dur = Math.round(route.total_journey_duration_min ?? route.total_duration_min ?? 0);
      const totalMinutes = h * 60 + m + dur;
      const arrHours = Math.floor(totalMinutes / 60) % 24;
      const arrMins = totalMinutes % 60;
      const format12h = (hours: number, mins: number) => {
        const period = hours >= 12 ? "pm" : "am";
        const h12 = hours % 12 === 0 ? 12 : hours % 12;
        const padH = h12 < 10 ? `0${h12}` : `${h12}`;
        const padM = mins < 10 ? `0${mins}` : `${mins}`;
        return `${padH}:${padM} ${period}`;
      };
      return {
        departs: format12h(h, m),
        arrives: format12h(arrHours, arrMins),
      };
    } catch {
      return { departs: "12:39 pm", arrives: "01:08 pm" };
    }
  };

  const times = computeDepartureArrival();

  // Route statistics strictly calculated from legs / standardized fields
  const walkingMeters = Math.round(
    route.walking_distance_meters ??
    legs
      .filter((l) => l.mode === "WALK")
      .reduce((sum, l) => sum + (l.distance_meters || (l.distance_km || 0) * 1000), 0)
  );

  const drivingMeters = Math.round(
    route.driving_distance_meters ??
    legs
      .filter((l) => ["CAB", "AUTO", "BIKE"].includes(l.mode))
      .reduce((sum, l) => sum + (l.distance_meters || (l.distance_km || 0) * 1000), 0)
  );

  const metroMeters = Math.round(
    route.metro_distance_meters ??
    legs
      .filter((l) => l.mode === "METRO")
      .reduce((sum, l) => sum + (l.distance_meters || (l.distance_km || 0) * 1000), 0)
  );

  const busMeters = Math.round(
    route.bus_distance_meters ??
    legs
      .filter((l) => l.mode === "BUS")
      .reduce((sum, l) => sum + (l.distance_meters || (l.distance_km || 0) * 1000), 0)
  );

  const totalFare = Math.round(route.total_estimated_fare ?? route.total_fare_inr);
  const totalDuration = Math.round(route.total_journey_duration_min ?? route.total_duration_min);
  const motorizedCount =
    route.motorized_legs_count ?? legs.filter((l) => l.mode !== "WALK").length;
  const transferCount = route.transfer_count;

  // Comparison note calculation
  const directCabFare = route.direct_cab_fare_inr || 129;
  const fareDiff = Math.round(totalFare - directCabFare);

  // Confidence & Source info
  const confidence = confidenceLabel(route.fare_estimate);
  const sourceLabel = fareLabel(route.fare_estimate);
  const sourceDesc = route.fare_estimate?.data_freshness_desc || "Provenance not available";
  const estimatedComparison = isEstimatedFare(route.fare_estimate);
  const isFreeWalkRoute = legs.length > 0 && legs.every((leg) => leg.mode === "WALK");
  const hasKnownFare =
    isFreeWalkRoute ||
    legs.some((leg) =>
      leg.mode !== "WALK" && (leg.fare ?? leg.fare_inr ?? 0) > 0
    ) || (route.total_estimated_fare ?? route.total_fare_inr ?? 0) > 0;

  // Traffic / Congestion Ratio (from backend fare_estimate.details or road legs)
  const rawCR = route.fare_estimate?.details?.congestion_ratio;
  const roadLegs = legs.filter((l) => ["CAB", "AUTO", "BIKE", "BUS"].includes(l.mode));
  const computedCR = (() => {
    if (typeof rawCR === "number" && !Number.isNaN(rawCR)) return rawCR;
    if (roadLegs.length === 0) return null;
    const roadDistKm = roadLegs.reduce((s, l) => s + (l.distance_meters || (l.distance_km || 0) * 1000), 0) / 1000;
    const roadDurMin = roadLegs.reduce((s, l) => s + (l.duration_seconds || (l.duration_min || 0) * 60), 0) / 60;
    if (roadDistKm <= 0) return null;
    const freeFlowMin = Math.max(1.0, (roadDistKm / 36.0) * 60.0);
    return Math.min(3.5, Math.max(0.8, roadDurMin / freeFlowMin));
  })();

  return (
    <div
      onClick={onSelect}
      className={`bg-white rounded-3xl border transition p-6 sm:p-7 space-y-4 shadow-xs hover:shadow-md cursor-pointer ${
        isSelected
          ? "border-teal-600 ring-2 ring-teal-600/20"
          : "border-slate-200/90 hover:border-slate-300"
      }`}
    >
      {/* Route Name & Title */}
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <h3 className="text-base sm:text-lg font-bold text-slate-900 tracking-tight m-0">
              {route.title}
            </h3>
            {route.route_name && route.route_name !== route.title && (
              <span className="text-[10px] font-mono px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 font-semibold border border-slate-200">
                {route.route_name}
              </span>
            )}
            {route.is_recommended && (
              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-teal-50 text-teal-800 border border-teal-200">
                ⭐ Recommended
              </span>
            )}
            {legs.some((leg) => leg.mode === "METRO") && (
              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-blue-50 text-blue-800 border border-blue-200">
                Estimated Metro Journey
              </span>
            )}
          </div>
          <p className="text-xs sm:text-sm text-slate-500 mt-1 m-0">
            Departs {times.departs} · Arrives {times.arrives}
          </p>
        </div>

        {/* View Details modal launcher */}
        {onOpenDetails && (
          <button
            onClick={(e) => {
              e.stopPropagation();
              onOpenDetails();
            }}
            className="text-xs text-teal-700 hover:text-teal-900 font-medium shrink-0 pt-1"
          >
            Details
          </button>
        )}
      </div>

      {/* Primary Metrics Row (EST. FARE, Duration, Walking, Transfers, Motorized Legs) */}
      <div className="grid grid-cols-5 gap-2 items-baseline pt-1 border-t border-slate-100">
        <div>
          <span className="text-[10px] sm:text-[11px] font-bold text-slate-400 uppercase tracking-wider block">
            EST. FARE
          </span>
          <span className={`text-2xl sm:text-3xl font-extrabold tracking-tight leading-none mt-1 block ${isFreeWalkRoute ? "text-emerald-600" : "text-slate-900"}`}>
            {isFreeWalkRoute ? "₹0" : hasKnownFare ? `₹${totalFare}` : "Unavailable"}
          </span>
          {hasFareBand(route.fare_estimate) && (
            <span className="text-[10px] text-slate-500 block mt-1">
              ₹{Math.round(route.fare_estimate.range_min!)}–₹{Math.round(route.fare_estimate.range_max!)} indicative band
            </span>
          )}
        </div>

        <div>
          <span className="text-[10px] sm:text-[11px] font-medium text-slate-400 block">
            Duration
          </span>
          <span className="text-xs sm:text-sm font-semibold text-slate-800 mt-1 block">
            {totalDuration} min
          </span>
        </div>

        <div>
          <span className="text-[10px] sm:text-[11px] font-medium text-slate-400 block">
            Walking
          </span>
          <span className="text-xs sm:text-sm font-semibold text-slate-800 mt-1 block">
            {walkingMeters >= 1000 ? `${(walkingMeters / 1000).toFixed(2)} km` : `${walkingMeters} m`}
          </span>
        </div>

        <div>
          <span className="text-[10px] sm:text-[11px] font-medium text-slate-400 block">
            Transfers
          </span>
          <span className="text-xs sm:text-sm font-semibold text-slate-800 mt-1 block">
            {transferCount}
          </span>
        </div>

        <div>
          <span className="text-[10px] sm:text-[11px] font-medium text-slate-400 block" title="Number of motorized transport legs (Cab, Auto, Bike, Metro, Bus)">
            Motorized Legs
          </span>
          <span className="text-xs sm:text-sm font-semibold text-slate-800 mt-1 block">
            {motorizedCount}
          </span>
        </div>
      </div>

      {/* Multimodal Segment Distances Breakdown Strip */}
      {(drivingMeters > 0 || metroMeters > 0 || busMeters > 0) && (
        <div className="flex items-center gap-2 flex-wrap text-[11px] font-medium text-slate-600 bg-slate-50/80 rounded-xl px-3 py-2 border border-slate-200/60">
          <span className="text-slate-400 font-bold uppercase tracking-wider text-[10px]">
            Breakdown:
          </span>
          {walkingMeters > 0 && (
            <span className="inline-flex items-center gap-1 text-amber-700 bg-amber-50 px-2 py-0.5 rounded-md border border-amber-200/60">
              🚶 Walk: {walkingMeters >= 1000 ? `${(walkingMeters / 1000).toFixed(2)} km` : `${walkingMeters} m`}
            </span>
          )}
          {drivingMeters > 0 && (
            <span className="inline-flex items-center gap-1 text-teal-700 bg-teal-50 px-2 py-0.5 rounded-md border border-teal-200/60">
              🚗 Driving: {(drivingMeters / 1000).toFixed(1)} km
            </span>
          )}
          {metroMeters > 0 && (
            <span className="inline-flex items-center gap-1 text-blue-700 bg-blue-50 px-2 py-0.5 rounded-md border border-blue-200/60">
              🚇 Metro: {(metroMeters / 1000).toFixed(1)} km
            </span>
          )}
          {busMeters > 0 && (
            <span className="inline-flex items-center gap-1 text-rose-700 bg-rose-50 px-2 py-0.5 rounded-md border border-rose-200/60">
              🚌 Bus: {(busMeters / 1000).toFixed(1)} km
            </span>
          )}
        </div>
      )}

      {/* Comparison with cheapest direct cab */}
      <div>
        {fareDiff > 0 ? (
          <p className="text-xs sm:text-sm font-medium text-amber-800 m-0">
            About ₹{fareDiff} more than the cheapest direct cab (₹{directCabFare})
          </p>
        ) : fareDiff < 0 ? (
          <p className="text-xs sm:text-sm font-medium text-emerald-700 m-0">
            {estimatedComparison ? "Estimated savings: " : "About "}₹{Math.abs(fareDiff)} cheaper than the direct cab ({estimatedComparison ? "indicative fares" : `Save ${Math.round((Math.abs(fareDiff) / directCabFare) * 100)}%`})
          </p>
        ) : (
          <p className="text-xs sm:text-sm font-medium text-slate-600 m-0">
            Same price as the cheapest direct cab (₹{directCabFare})
          </p>
        )}
      </div>

      {/* Confidence Pill / Badge & Source + Live Traffic Status */}
      <div className="flex items-center gap-2 flex-wrap">
        <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] sm:text-xs font-medium text-slate-700 bg-slate-100 border border-slate-200">
          <ShieldCheck className="w-3.5 h-3.5 text-teal-600" />
          <span>{confidence}</span>
          <span className="text-slate-400">•</span>
          <span className="text-slate-600 truncate max-w-[280px]">{sourceLabel}</span>
        </span>
        {computedCR !== null && (
          <span
            className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] sm:text-xs font-semibold border ${
              computedCR >= 1.4
                ? "bg-rose-50 text-rose-700 border-rose-200"
                : computedCR >= 1.15
                ? "bg-amber-50 text-amber-800 border-amber-200"
                : "bg-emerald-50 text-emerald-700 border-emerald-200"
            }`}
            title={`Congestion Ratio: ${computedCR.toFixed(2)}x vs 36 km/h free-flow`}
          >
            {computedCR >= 1.4 ? (
              <AlertTriangle className="w-3.5 h-3.5 text-rose-600" />
            ) : (
              <Activity className="w-3.5 h-3.5" />
            )}
            <span>
              {computedCR >= 1.4
                ? `Heavy Traffic (${computedCR.toFixed(2)}x)`
                : computedCR >= 1.15
                ? `Moderate Traffic (${computedCR.toFixed(2)}x)`
                : `Clear Traffic (${computedCR.toFixed(2)}x)`}
            </span>
          </span>
        )}
      </div>

      {/* Vehicle / Mode Chips */}
      <div className="flex items-center gap-2 flex-wrap">
        {legs
          .filter((s) => s.mode !== "WALK")
          .map((seg, idx) => {
            const Icon = getModeIcon(seg.mode);
            let label =
              seg.vehicle_or_transit_details?.category ||
              seg.vehicle_name ||
              seg.provider ||
              seg.mode;
            if (seg.mode === "BUS") {
              const busNo =
                seg.vehicle_or_transit_details?.bus_no ||
                seg.vehicle_or_transit_details?.bus_route?.replace(/^Route\s*/i, "");
              label = busNo ? `Bus ${busNo}` : (seg.provider ? `${seg.provider} Bus` : "Bus");
            }
            return (
              <div
                key={idx}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-100 text-slate-700 text-xs font-medium border border-slate-200/60"
              >
                <Icon className="w-3.5 h-3.5 text-slate-600 shrink-0" />
                <span>{label}</span>
              </div>
            );
          })}
      </div>

      {/* Accordion: Step-by-step breakdown (Section 7) */}
      <div className="pt-2 border-t border-slate-100">
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            setIsBreakdownOpen(!isBreakdownOpen);
          }}
          className="w-full flex items-center justify-between text-teal-700 hover:text-teal-800 text-xs sm:text-sm font-semibold py-1 transition cursor-pointer"
        >
          <span>Step-by-step journey breakdown ({legs.length} segments)</span>
          {isBreakdownOpen ? (
            <ChevronUp className="w-4 h-4 text-teal-700" />
          ) : (
            <ChevronDown className="w-4 h-4 text-teal-700" />
          )}
        </button>

        {/* Expanded Steps matching exact Section 7 requirements */}
        {isBreakdownOpen && (
          <div className="mt-4 pt-3 border-t border-slate-100 space-y-4">
            <div className="relative pl-7 space-y-4 before:absolute before:left-3 before:top-2 before:bottom-2 before:w-0.5 before:bg-slate-200">
              {legs.map((leg, idx) => {
                const Icon = getModeIcon(leg.mode);
                const color = getModeColor(leg.mode, leg.line_color);
                const legDistM = leg.distance_meters ?? ((leg.distance_km || 0) * 1000);
                const legDurMin = Math.round(
                  leg.duration_seconds ? leg.duration_seconds / 60 : (leg.duration_min || 0)
                );
                const legFare = Math.round(leg.fare ?? (leg.fare_inr || 0));

                const distDisplay =
                  legDistM < 1000
                    ? `${Math.round(legDistM)} m`
                    : `${(legDistM / 1000).toFixed(2)} km`;

                // Title based on mode & provider
                let stepTitle = "";
                if (leg.mode === "WALK") {
                  stepTitle =
                    idx === 0
                      ? `Walk to pickup / ${leg.end_location?.name || leg.to_name || "station"}`
                      : idx === legs.length - 1
                      ? `Walk to destination (${leg.end_location?.name || leg.to_name})`
                      : `Walk to ${leg.end_location?.name || leg.to_name}`;
                } else if (leg.mode === "METRO") {
                  stepTitle = `${leg.provider || "DMRC"} Metro`;
                } else if (leg.mode === "BUS") {
                  const busNo =
                    leg.vehicle_or_transit_details?.bus_no ||
                    leg.vehicle_or_transit_details?.bus_route?.replace(/^Route\s*/i, "");
                  stepTitle = busNo
                    ? `${leg.provider || "DTC"} Bus (Route ${busNo})`
                    : `${leg.provider || "DTC"} Bus`;
                } else if (leg.mode === "AUTO") {
                  stepTitle = `${leg.provider || "Rapido"} Auto`;
                } else if (leg.mode === "CAB") {
                  stepTitle = `${leg.provider || "Uber"} Cab (${leg.vehicle_or_transit_details?.category || leg.vehicle_name || "Direct"})`;
                } else if (leg.mode === "BIKE") {
                  stepTitle = `${leg.provider || "Rapido"} Bike Taxi`;
                } else {
                  stepTitle = leg.vehicle_name || leg.provider || leg.mode;
                }

                return (
                  <div key={leg.leg_id || idx} className="relative">
                    {/* Icon circle */}
                    <div
                      className="absolute -left-7 top-0 w-6 h-6 rounded-full flex items-center justify-center text-white border-2 border-white shadow-xs font-bold text-[10px]"
                      style={{ backgroundColor: color }}
                    >
                      <Icon className="w-3.5 h-3.5 text-white" />
                    </div>

                    <div className="bg-slate-50/90 rounded-2xl p-3.5 border border-slate-200/80 text-xs space-y-1.5 shadow-2xs">
                      {/* Step Header */}
                      <div className="flex items-center justify-between font-bold text-slate-900">
                        <span className="flex items-center gap-1.5">
                          <span className="text-[11px] text-slate-400 font-mono">
                            {idx + 1}.
                          </span>
                          <span>{stepTitle}</span>
                        </span>
                        <span className="font-mono text-slate-800 font-bold">
                          {legFare > 0 ? `₹${legFare}` : "₹0"}
                        </span>
                      </div>

                      {/* Stat summary line: 150 m | 2 min | ₹0 */}
                      <div className="text-[11px] font-semibold text-slate-700 flex items-center gap-2">
                        <span>{distDisplay}</span>
                        <span className="text-slate-300">•</span>
                        <span>{legDurMin} min</span>
                        <span className="text-slate-300">•</span>
                        <span className={legFare > 0 ? "text-slate-900" : "text-emerald-700"}>
                          {legFare > 0 ? `₹${legFare}` : "Free"}
                        </span>
                      </div>

                      {/* Location endpoints */}
                      <div className="text-slate-600 text-[11px] leading-relaxed pt-0.5">
                        <div className="flex items-center gap-1 text-slate-700 font-medium">
                          <MapPin className="w-3 h-3 text-emerald-600 shrink-0" />
                          <span className="truncate">{leg.start_location?.name || leg.from_name}</span>
                          <ArrowRight className="w-3 h-3 text-slate-400 shrink-0" />
                          <span className="truncate">{leg.end_location?.name || leg.to_name}</span>
                        </div>
                      </div>

                      {/* Transit specific details (station count, line name, etc.) */}
                      {leg.vehicle_or_transit_details && (
                        <div className="text-[11px] text-slate-500 pt-1 space-y-0.5">
                          {leg.vehicle_or_transit_details.line_name && (
                            <div className="flex items-center gap-1.5">
                              <span
                                className="w-2.5 h-2.5 rounded-full inline-block shrink-0"
                                style={{ backgroundColor: color }}
                              />
                              <span className="font-semibold text-slate-800">
                                {leg.vehicle_or_transit_details.line_name} Line
                              </span>
                              {leg.vehicle_or_transit_details.station_count && (
                                <span className="text-slate-500">
                                  ({leg.vehicle_or_transit_details.station_count} stations
                                  {leg.vehicle_or_transit_details.interchanges
                                    ? `, ${leg.vehicle_or_transit_details.interchanges} interchange`
                                    : ""}
                                  )
                                </span>
                              )}
                            </div>
                          )}
                          {leg.vehicle_or_transit_details.line_segments && (
                            <div className="space-y-0.5">
                              {leg.vehicle_or_transit_details.line_segments.map((segment: any, segmentIndex: number) => (
                                <div key={segmentIndex} className="text-slate-700">
                                  <span className="font-semibold">{segment.line} Line:</span>{" "}
                                  {segment.stations?.join(" → ") || `${segment.from} → ${segment.to}`}
                                </div>
                              ))}
                            </div>
                          )}
                          {leg.vehicle_or_transit_details.interchange_stations?.length > 0 && (
                            <div>
                              Interchanges: {leg.vehicle_or_transit_details.interchange_stations.join(", ")}
                            </div>
                          )}
                          {leg.vehicle_or_transit_details.duration_status && (
                            <div>Travel estimate: {leg.vehicle_or_transit_details.duration_status}</div>
                          )}
                          {leg.mode === "METRO" && (
                            <div className="pt-0.5">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  const lineHint =
                                    leg.vehicle_or_transit_details?.line_segments?.[0]?.line ||
                                    leg.vehicle_or_transit_details?.line_name ||
                                    "";
                                  openMetroRouteExplorer(lineHint);
                                }}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-blue-50 hover:bg-blue-100 text-blue-700 border border-blue-200 text-[10px] font-semibold transition cursor-pointer"
                              >
                                <Train className="w-3 h-3" />
                                <span>View Metro Line &amp; Stations</span>
                              </button>
                            </div>
                          )}
                          {leg.vehicle_or_transit_details.bus_route && (() => {
                            const rawBusNo =
                              leg.vehicle_or_transit_details.bus_no ||
                              String(leg.vehicle_or_transit_details.bus_route).replace(/^Route\s*/i, "").split(",")[0].trim();
                            return (
                              <div className="space-y-1 pt-0.5">
                                <div className="flex items-center gap-1.5 flex-wrap">
                                  <span
                                    className="w-2.5 h-2.5 rounded-full inline-block shrink-0"
                                    style={{ backgroundColor: color }}
                                  />
                                  <span className="font-semibold text-slate-800">
                                    Bus No. {rawBusNo}
                                  </span>
                                  {leg.vehicle_or_transit_details.boarding_stop && (
                                    <span className="text-slate-600">
                                      · Boarding: {leg.vehicle_or_transit_details.boarding_stop} → {leg.vehicle_or_transit_details.destination_stop}
                                    </span>
                                  )}
                                  {leg.vehicle_or_transit_details.interchange_terminal && (
                                    <span className="text-slate-500 text-[10px]">
                                      (Towards {leg.vehicle_or_transit_details.interchange_terminal.split("/")[0].trim()})
                                    </span>
                                  )}
                                </div>
                                {leg.vehicle_or_transit_details.intermediate_stops?.length > 0 && (
                                  <div className="text-[11px] text-slate-600">
                                    Stops: {leg.vehicle_or_transit_details.intermediate_stops.join(" → ")}
                                  </div>
                                )}
                                <div className="flex items-center gap-2 flex-wrap pt-0.5">
                                  {leg.vehicle_or_transit_details.live_tracking && (
                                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 text-[10px] font-semibold">
                                      🟢 Live {leg.vehicle_or_transit_details.bus_registration}
                                      {leg.vehicle_or_transit_details.live_eta_min ? ` · ~${leg.vehicle_or_transit_details.live_eta_min}m` : ""}
                                    </span>
                                  )}
                                  {typeof leg.vehicle_or_transit_details.one_delhi_qr_fare === "number" &&
                                    leg.vehicle_or_transit_details.one_delhi_qr_fare > 0 && (
                                      <span className="text-[10px] font-medium text-teal-700 bg-teal-50 px-2 py-0.5 rounded-full border border-teal-200/80">
                                        One Delhi QR: ₹{leg.vehicle_or_transit_details.one_delhi_qr_fare} (10% off)
                                      </span>
                                    )}
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      openBusRouteExplorer(rawBusNo);
                                    }}
                                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 text-[10px] font-semibold transition cursor-pointer"
                                  >
                                    <Bus className="w-3 h-3" />
                                    <span>View Bus Route &amp; Stops (BusPe)</span>
                                  </button>
                                </div>
                              </div>
                            );
                          })()}
                        </div>
                      )}

                      {/* Instructions if present */}
                      {leg.instructions && (
                        <p className="text-[11px] text-slate-500 m-0 pt-0.5 italic">
                          {leg.instructions}
                        </p>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {/* Footnote */}
      <p className="text-[11px] text-slate-400 mt-2 m-0">
        {sourceLabel}: {sourceDesc}. Depart: {times.departs} · Arrive: {times.arrives}.
      </p>
    </div>
  );
});
