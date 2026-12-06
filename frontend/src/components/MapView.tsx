import React, { useEffect, useRef, useState, useCallback } from "react";
import * as maplibregl from "maplibre-gl";
import maplibreWorkerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "maplibre-gl/dist/maplibre-gl.css";

if (typeof (maplibregl as any).setWorkerUrl === "function") {
  (maplibregl as any).setWorkerUrl(maplibreWorkerUrl);
}
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { RouteOption, RouteLeg, LiveBusVehicle, MetroNetworkMap } from "../types";
import { getLiveBuses, getMetroNetworkMap } from "../api/client";
import { locationService } from "../services/locationService";
import { useMobilityStore } from "../store/mobilityStore";
import {
  Layers,
  Loader2,
  Sun,
  Moon,
  Crosshair,
  Compass,
  Bus,
  Train,
  X,
} from "lucide-react";
import {
  OLA_MAPS_KEY,
  OLA_MAPS_LIGHT_STYLE,
  OLA_MAPS_DARK_STYLE,
  getOlaMapsStyleObject,
  decodePolyline,
} from "../services/olaMaps";

// Color mapping strictly matching specification:
// - Metro: Blue solid polyline (#2563EB)
// - Cab/Auto: Teal solid polyline (#0D9488)
// - Bike: Purple solid polyline (#9333EA)
// - Walking: Orange dashed polyline (#EA580C)
// - Bus: Red solid polyline (#DC2626)
export const getSegmentColor = (mode: string, customColor?: string): string => {
  if (customColor) return customColor;
  switch (mode) {
    case "METRO":
      return "#2563EB"; // Blue
    case "BUS":
      return "#DC2626"; // Red
    case "WALK":
      return "#EA580C"; // Orange
    case "BIKE":
      return "#9333EA"; // Purple
    case "CAB":
    case "AUTO":
    case "UBER":
    case "OLA":
    case "RAPIDO":
    default:
      return "#0D9488"; // Teal
  }
};

interface Props {
  selectedRoute: RouteOption | null;
}

type MapTheme = "roadmap" | "dark";
type MapEngine = "olamaps" | "leaflet";

function createPinDOM(color: string, letter: string, title: string): HTMLElement {
  const container = document.createElement("div");
  container.className = "custom-ola-pin";
  container.title = title;
  container.style.width = "34px";
  container.style.height = "42px";
  container.style.cursor = "pointer";

  container.innerHTML = `
    <div style="
      position: relative;
      width: 34px;
      height: 42px;
      display: flex;
      align-items: flex-start;
      justify-content: center;
      padding-top: 2px;
    ">
      <div style="
        width: 30px;
        height: 30px;
        border-radius: 50%;
        background: ${color};
        border: 3px solid #ffffff;
        box-shadow: 0 4px 12px rgba(0,0,0,0.35);
        display: flex;
        align-items: center;
        justify-content: center;
        color: #ffffff;
        font-weight: 700;
        font-size: 13px;
        font-family: system-ui, sans-serif;
      ">
        ${letter}
      </div>
      <div style="
        position: absolute;
        bottom: 2px;
        left: 12px;
        width: 0;
        height: 0;
        border-left: 5px solid transparent;
        border-right: 5px solid transparent;
        border-top: 8px solid ${color};
      "></div>
    </div>
  `;
  return container;
}

function createBusMarkerDOM(bus: LiveBusVehicle): HTMLElement {
  const isCluster = bus.operator_type === "CLUSTER";
  const bg = isCluster ? "#EA580C" : "#16A34A";
  const el = document.createElement("div");
  el.style.cssText = `
    padding: 2px 6px;
    border-radius: 999px;
    background: ${bg};
    color: #ffffff;
    font-size: 10px;
    font-weight: 700;
    font-family: system-ui, sans-serif;
    border: 2px solid #ffffff;
    box-shadow: 0 2px 8px rgba(0,0,0,0.3);
    cursor: pointer;
    white-space: nowrap;
  `;
  el.textContent = `🚌 ${bus.vehicle_id.slice(-4)}`;
  el.title = `${bus.vehicle_id} (${bus.speed_kmh} km/h)`;
  return el;
}

export const MapView: React.FC<Props> = ({ selectedRoute }) => {
  const {
    pickupLocation,
    destLocation,
    setPickupLocation,
    setDestLocation,
    currentGPSLocation,
    selectedBusRouteDetail,
    setSelectedBusRouteDetail,
    selectedMetroLineDetail,
    setSelectedMetroLineDetail,
    showMetroNetworkMap,
    setShowMetroNetworkMap,
    openMetroRouteExplorer,
  } = useMobilityStore();

  const mapContainerRef = useRef<HTMLDivElement>(null);
  const leafletContainerRef = useRef<HTMLDivElement>(null);

  // Ola Maps (MapLibre GL) instances
  const olaMapRef = useRef<maplibregl.Map | null>(null);
  const olaMarkersRef = useRef<maplibregl.Marker[]>([]);
  const olaPopupsRef = useRef<maplibregl.Popup[]>([]);
  const activeLegLayersRef = useRef<string[]>([]);
  const activeLegSourcesRef = useRef<string[]>([]);

  // Leaflet fallback instances
  const leafletMapRef = useRef<L.Map | null>(null);
  const leafletLayersRef = useRef<L.LayerGroup | null>(null);

  const [mapEngine, setMapEngine] = useState<MapEngine>("olamaps");
  const [mapTheme, setMapTheme] = useState<MapTheme>("roadmap");
  const [mapLoaded, setMapLoaded] = useState(false);
  const [leafletReady, setLeafletReady] = useState(false);
  const [showLiveBuses, setShowLiveBuses] = useState(false);
  const [liveBuses, setLiveBuses] = useState<LiveBusVehicle[]>([]);
  const [liveBusesLoading, setLiveBusesLoading] = useState(false);
  const [metroNetwork, setMetroNetwork] = useState<MetroNetworkMap | null>(null);
  const [metroNetworkLoading, setMetroNetworkLoading] = useState(false);

  // Helper to extract legs
  const getLegs = (route: RouteOption | null): RouteLeg[] => {
    if (!route) return [];
    if (route.legs && route.legs.length > 0) return route.legs;
    return route.segments || [];
  };

  // ─── Clear Ola Maps Overlays ──────────────────────────────────────────────
  const clearOlaOverlays = useCallback(() => {
    const map = olaMapRef.current;
    if (map) {
      // Remove leg layers
      activeLegLayersRef.current.forEach((layerId) => {
        try {
          if (map.getLayer(layerId)) map.removeLayer(layerId);
        } catch {}
      });
      activeLegLayersRef.current = [];

      // Remove leg sources
      activeLegSourcesRef.current.forEach((sourceId) => {
        try {
          if (map.getSource(sourceId)) map.removeSource(sourceId);
        } catch {}
      });
      activeLegSourcesRef.current = [];
    }

    // Remove markers
    olaMarkersRef.current.forEach((m) => m.remove());
    olaMarkersRef.current = [];

    // Remove popups
    olaPopupsRef.current.forEach((p) => p.remove());
    olaPopupsRef.current = [];
  }, []);

  // ─── Initialize Ola Maps ──────────────────────────────────────────────────
  const initOlaMap = useCallback(async () => {
    if (!mapContainerRef.current || olaMapRef.current) return;

    try {
      const styleObj = await getOlaMapsStyleObject(mapTheme);
      if (!mapContainerRef.current || olaMapRef.current) return;

      // If remote Ola Maps style failed (only minimal 1-layer background returned), fall back to OSM Leaflet
      if (styleObj?.name === "Ola Maps" && (!styleObj.layers || styleObj.layers.length <= 1)) {
        console.warn("Ola Maps style unavailable, switching to Leaflet OpenStreetMap fallback.");
        setMapEngine("leaflet");
        setMapLoaded(true);
        return;
      }

      const map = new maplibregl.Map({
        container: mapContainerRef.current,
        style: styleObj,
        center: [77.209, 28.6139], // Delhi Center [lon, lat]
        zoom: 12,
        maxZoom: 14,
        attributionControl: false,
        transformRequest: (url: string) => {
          if (url.includes("olamaps.io") && !url.includes("api_key=")) {
            const sep = url.includes("?") ? "&" : "?";
            return { url: `${url}${sep}api_key=${OLA_MAPS_KEY}` };
          }
          return { url };
        },
      });

      // Controls
      map.addControl(new maplibregl.NavigationControl({ showCompass: true }), "top-right");
      map.addControl(
        new maplibregl.AttributionControl({
          customAttribution: "© <a href='https://maps.olakrutrim.com' target='_blank' rel='noreferrer'>Ola Maps</a>",
          compact: true,
        }),
        "bottom-right"
      );

      map.on("load", () => {
        setMapLoaded(true);
        map.resize();
      });

      let olaTileErrors = 0;
      map.on("error", (e: any) => {
        const msg = e?.error?.message || "";
        console.warn("[Ola Maps Notice]", msg || e);
        olaTileErrors += 1;
        const status = e?.error?.status;
        if (
          status === 401 ||
          status === 403 ||
          olaTileErrors >= 3
        ) {
          console.warn("Switching to Leaflet OpenStreetMap due to Ola Maps tile/style errors.");
          setMapEngine("leaflet");
          setMapLoaded(true);
        }
      });

      // Safety timeout in case load event was missed
      setTimeout(() => {
        if (!mapLoaded && mapContainerRef.current) {
          setMapLoaded(true);
          map.resize();
        }
      }, 3000);

      // Interactive Click to inspect Metro station or set location
      map.on("click", (e: maplibregl.MapMouseEvent) => {
        try {
          const stationLayers = ["metro-network-stations"].filter((id) => Boolean(map.getLayer(id)));
          if (stationLayers.length > 0) {
            const hits = map.queryRenderedFeatures(e.point, { layers: stationLayers });
            if (hits.length > 0) {
              const props = hits[0].properties || {};
              const geom = hits[0].geometry as any;
              const coords = geom?.coordinates || [e.lngLat.lng, e.lngLat.lat];
              const popup = new maplibregl.Popup({ offset: 14, closeButton: true })
                .setLngLat(coords)
                .setHTML(`
                  <div style="font-family: system-ui, sans-serif; padding: 4px; font-size: 12px; max-width: 240px;">
                    <div style="display:flex;align-items:center;gap:6px;">
                      <span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${props.color || "#2563EB"};"></span>
                      <strong style="color:#0f172a;">${props.name || "Metro Station"}</strong>
                    </div>
                    <div style="margin-top:3px;color:#475569;font-size:11px;">${props.displayName || props.lineName || ""}</div>
                  </div>
                `)
                .addTo(map);
              olaPopupsRef.current.push(popup);
              return;
            }
          }
          const lineLayers = ["metro-network-lines"].filter((id) => Boolean(map.getLayer(id)));
          if (lineLayers.length > 0) {
            const lineHits = map.queryRenderedFeatures(e.point, { layers: lineLayers });
            if (lineHits.length > 0) {
              const props = lineHits[0].properties || {};
              const popup = new maplibregl.Popup({ offset: 10, closeButton: true })
                .setLngLat(e.lngLat)
                .setHTML(`
                  <div style="font-family: system-ui, sans-serif; padding: 4px; font-size: 12px;">
                    <span style="display:inline-block;padding:2px 6px;border-radius:4px;background:${props.color || "#2563EB"};color:#fff;font-weight:700;font-size:11px;">
                      Line ${props.lineCode || ""} · ${props.displayName || ""}
                    </span>
                    <div style="margin-top:4px;color:#475569;font-size:11px;">
                      ${props.stationCount || 0} stations · ${props.distanceKm || 0} km
                    </div>
                  </div>
                `)
                .addTo(map);
              olaPopupsRef.current.push(popup);
              return;
            }
          }
        } catch {}

        const { lng, lat } = e.lngLat;
        const popupDiv = document.createElement("div");
        popupDiv.style.fontFamily = "system-ui, sans-serif";
        popupDiv.style.padding = "6px";
        popupDiv.style.fontSize = "12px";
        popupDiv.style.minWidth = "170px";

        popupDiv.innerHTML = `
          <div style="font-weight: 700; margin-bottom: 4px; color: #0f172a;">Set Map Location</div>
          <div style="font-size: 10px; color: #64748b; margin-bottom: 8px; font-family: monospace;">${lat.toFixed(4)}, ${lng.toFixed(4)}</div>
          <div style="display: flex; gap: 6px;">
            <button id="ola-set-pickup" style="background:#10B981; color:white; border:none; padding:5px 9px; border-radius:6px; font-size:11px; cursor:pointer; font-weight:700;">Set Pickup</button>
            <button id="ola-set-dest" style="background:#EF4444; color:white; border:none; padding:5px 9px; border-radius:6px; font-size:11px; cursor:pointer; font-weight:700;">Set Destination</button>
          </div>
        `;

        const popup = new maplibregl.Popup({ offset: 15, closeButton: true })
          .setLngLat([lng, lat])
          .setDOMContent(popupDiv)
          .addTo(map);

        olaPopupsRef.current.push(popup);

        setTimeout(() => {
          popupDiv.querySelector("#ola-set-pickup")?.addEventListener("click", async () => {
            popup.remove();
            const loc = await locationService.reverseGeocode(lat, lng, "MAP_PIN");
            setPickupLocation(loc);
          });
          popupDiv.querySelector("#ola-set-dest")?.addEventListener("click", async () => {
            popup.remove();
            const loc = await locationService.reverseGeocode(lat, lng, "MAP_PIN");
            setDestLocation(loc);
          });
        }, 50);
      });

      olaMapRef.current = map;
    } catch (err) {
      console.warn("Ola Maps initialization failed, falling back to Leaflet:", err);
      setMapEngine("leaflet");
    }
  }, [mapTheme, setPickupLocation, setDestLocation]);

  // ─── Initialize Leaflet Fallback ──────────────────────────────────────────
  const initLeafletMap = useCallback(() => {
    if (!leafletContainerRef.current) return;
    if (leafletMapRef.current) {
      setTimeout(() => leafletMapRef.current?.invalidateSize(), 80);
      return;
    }

    const lmap = L.map(leafletContainerRef.current, {
      center: [28.6139, 77.209],
      zoom: 12,
      zoomControl: false,
    });
    L.control.zoom({ position: "topright" }).addTo(lmap);

    // OpenStreetMap clean fallback tiles (No API key watermark required)
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "© OpenStreetMap contributors",
    }).addTo(lmap);

    const layerGroup = L.layerGroup().addTo(lmap);
    leafletMapRef.current = lmap;
    leafletLayersRef.current = layerGroup;
    setLeafletReady(true);
    setTimeout(() => lmap.invalidateSize(), 100);
  }, []);

  // ─── Render Ola Maps Multi-Segment Route ──────────────────────────────────
  const renderOlaRoute = useCallback(() => {
    const map = olaMapRef.current;
    if (!map) return;

    clearOlaOverlays();
    const legs = getLegs(selectedRoute);
    const bounds = new maplibregl.LngLatBounds();
    const isInspectingBusRoute = Boolean(
      selectedBusRouteDetail && selectedBusRouteDetail.polyline_coordinates.length >= 2
    );
    const isInspectingMetroLine = Boolean(
      selectedMetroLineDetail && selectedMetroLineDetail.polyline_coordinates.length >= 2
    );
    const isInspectingNetwork = Boolean(showMetroNetworkMap && metroNetwork);
    const hideRouteLegs = isInspectingBusRoute || isInspectingMetroLine || isInspectingNetwork;

    // 1. Draw each individual leg polyline (hidden while inspecting a transit corridor or full Metro map)
    if (!hideRouteLegs && legs.length > 0) {
      legs.forEach((leg, index) => {
        let coords: Array<[number, number]> = [];

        // Check decoded_coordinates or path_coords: [lat, lon] -> maplibre wants [lon, lat]
        if (leg.decoded_coordinates && leg.decoded_coordinates.length > 0) {
          coords = leg.decoded_coordinates.map((c) => [c[1], c[0]]);
        } else if (leg.path_coords && leg.path_coords.length > 0) {
          coords = leg.path_coords.map((c) => [c[1], c[0]]);
        } else if (leg.encoded_polyline) {
          const dec = decodePolyline(leg.encoded_polyline);
          coords = dec.map(([lat, lon]) => [lon, lat]);
        } else if (leg.start_location && leg.end_location) {
          coords = [
            [leg.start_location.longitude, leg.start_location.latitude],
            [leg.end_location.longitude, leg.end_location.latitude],
          ];
        }

        if (coords.length === 0) return;
        coords.forEach((c) => bounds.extend(c));

        const color = getSegmentColor(leg.mode, leg.line_color);
        const isWalk = leg.mode === "WALK";

        const sourceId = `ola-leg-source-${index}`;
        const casingLayerId = `ola-leg-casing-${index}`;
        const mainLayerId = `ola-leg-line-${index}`;

        try {
          // Add GeoJSON source
          map.addSource(sourceId, {
            type: "geojson",
            data: {
              type: "Feature",
              geometry: {
                type: "LineString",
                coordinates: coords,
              },
              properties: {
                legIndex: index,
                mode: leg.mode,
                provider: leg.provider,
                fare: leg.fare,
                instructions: leg.instructions,
              },
            },
          });
          activeLegSourcesRef.current.push(sourceId);

          // Casing layer for high-contrast visibility
          map.addLayer({
            id: casingLayerId,
            type: "line",
            source: sourceId,
            layout: {
              "line-cap": "round",
              "line-join": "round",
            },
            paint: {
              "line-color": "#ffffff",
              "line-width": isWalk ? 5 : 7,
              "line-opacity": 0.85,
            },
          });
          activeLegLayersRef.current.push(casingLayerId);

          // Main route line layer
          map.addLayer({
            id: mainLayerId,
            type: "line",
            source: sourceId,
            layout: {
              "line-cap": "round",
              "line-join": "round",
            },
            paint: {
              "line-color": color,
              "line-width": isWalk ? 3.5 : 5,
              ...(isWalk ? { "line-dasharray": [2, 2] } : {}),
            },
          });
          activeLegLayersRef.current.push(mainLayerId);

          // Leg click popup
          map.on("click", mainLayerId, (e: any) => {
            const distKm = (
              leg.distance_meters ? leg.distance_meters / 1000 : leg.distance_km || 0
            ).toFixed(2);
            const durMin = Math.round(
              leg.duration_seconds ? leg.duration_seconds / 60 : leg.duration_min || 0
            );
            const fare = Math.round(leg.fare ?? leg.fare_inr ?? 0);

            const busNo = leg.vehicle_or_transit_details?.bus_no ||
              leg.vehicle_or_transit_details?.bus_route?.replace(/^Route\s*/i, "");
            const legHeader = leg.mode === "BUS" && busNo
              ? `DTC Bus No. ${busNo}`
              : `${leg.mode} (${leg.provider})`;

            const popup = new maplibregl.Popup({ offset: 12, closeButton: true })
              .setLngLat(e.lngLat)
              .setHTML(`
                <div style="font-family: system-ui, sans-serif; padding: 6px 2px; font-size: 12px; max-width: 240px;">
                  <div style="display:flex;align-items:center;gap:6px;margin-bottom:4px;">
                    <span style="display:inline-block;width:10px;height:10px;background:${color};border-radius:50%;"></span>
                    <strong style="color: #0f172a; font-size: 13px;">${index + 1}. ${legHeader}</strong>
                  </div>
                  <div style="color: #475569; font-size: 11px; margin-bottom: 4px;">
                    ${leg.start_location?.name || leg.from_name || "Origin"} → ${leg.end_location?.name || leg.to_name || "Destination"}
                  </div>
                  <div style="color: #64748b; font-size: 11px; font-weight: 500;">
                    ${distKm} km • ${durMin} min • ${fare > 0 ? `₹${fare}` : "Free"}
                  </div>
                  ${leg.instructions ? `<div style="color: #94a3b8; font-size: 10px; margin-top: 4px; font-style: italic;">${leg.instructions}</div>` : ""}
                </div>
              `)
              .addTo(map);

            olaPopupsRef.current.push(popup);
          });

          map.on("mouseenter", mainLayerId, () => {
            map.getCanvas().style.cursor = "pointer";
          });
          map.on("mouseleave", mainLayerId, () => {
            map.getCanvas().style.cursor = "";
          });
        } catch (e) {
          console.debug("Failed adding layer:", e);
        }
      });
    }

    // 2. Green Pickup Marker at origin (Draggable)
    const pLat = pickupLocation?.latitude ?? (legs[0]?.decoded_coordinates?.[0]?.[0] || legs[0]?.start_location?.latitude);
    const pLon = pickupLocation?.longitude ?? (legs[0]?.decoded_coordinates?.[0]?.[1] || legs[0]?.start_location?.longitude);
    const pAddress = pickupLocation?.formatted_address || pickupLocation?.name || legs[0]?.start_location?.name || "Pickup Location";

    if (!hideRouteLegs && pLat !== undefined && pLon !== undefined && !isNaN(pLat) && !isNaN(pLon)) {
      const pinEl = createPinDOM("#10B981", "P", `Pickup: ${pAddress} (Drag to move)`);
      const originMarker = new maplibregl.Marker({ element: pinEl, draggable: true, anchor: "bottom" })
        .setLngLat([pLon, pLat])
        .addTo(map);

      originMarker.on("dragend", async () => {
        const lngLat = originMarker.getLngLat();
        const loc = await locationService.reverseGeocode(lngLat.lat, lngLat.lng, "MAP_PIN");
        setPickupLocation(loc);
      });

      originMarker.getElement().addEventListener("click", (e: MouseEvent) => {
        e.stopPropagation();
        new maplibregl.Popup({ offset: 25 })
          .setLngLat([pLon, pLat])
          .setHTML(`
            <div style="font-family: system-ui, sans-serif; padding: 4px; font-size: 12px; max-width: 240px;">
              <strong style="color: #059669;">🟢 Pickup Location (Draggable)</strong><br/>
              <div style="margin-top: 3px; font-weight: 600; color: #1e293b;">${pAddress}</div>
              <div style="margin-top: 2px; font-size: 10px; color: #64748b; font-family: monospace;">${pLat.toFixed(6)}, ${pLon.toFixed(6)}</div>
            </div>
          `)
          .addTo(map);
      });

      olaMarkersRef.current.push(originMarker);
      bounds.extend([pLon, pLat]);
    }

    // 3. Red Destination Marker (Draggable)
    const lastLeg = legs.length > 0 ? legs[legs.length - 1] : null;
    const lastCoordsArr = lastLeg?.decoded_coordinates || lastLeg?.path_coords || [];
    const lastPoint = lastCoordsArr.length > 0
      ? lastCoordsArr[lastCoordsArr.length - 1]
      : [lastLeg?.end_location?.latitude, lastLeg?.end_location?.longitude];

    const dLat = destLocation?.latitude ?? (lastPoint?.[0] as number | undefined);
    const dLon = destLocation?.longitude ?? (lastPoint?.[1] as number | undefined);
    const dAddress = destLocation?.formatted_address || destLocation?.name || lastLeg?.end_location?.name || "Final Destination";

    if (!hideRouteLegs && dLat !== undefined && dLon !== undefined && !isNaN(dLat) && !isNaN(dLon)) {
      const pinEl = createPinDOM("#EF4444", "D", `Destination: ${dAddress} (Drag to move)`);
      const destMarker = new maplibregl.Marker({ element: pinEl, draggable: true, anchor: "bottom" })
        .setLngLat([dLon, dLat])
        .addTo(map);

      destMarker.on("dragend", async () => {
        const lngLat = destMarker.getLngLat();
        const loc = await locationService.reverseGeocode(lngLat.lat, lngLat.lng, "MAP_PIN");
        setDestLocation(loc);
      });

      destMarker.getElement().addEventListener("click", (e: MouseEvent) => {
        e.stopPropagation();
        new maplibregl.Popup({ offset: 25 })
          .setLngLat([dLon, dLat])
          .setHTML(`
            <div style="font-family: system-ui, sans-serif; padding: 4px; font-size: 12px; max-width: 240px;">
              <strong style="color: #dc2626;">🔴 Final Destination (Draggable)</strong><br/>
              <div style="margin-top: 3px; font-weight: 600; color: #1e293b;">${dAddress}</div>
              <div style="margin-top: 2px; font-size: 10px; color: #64748b; font-family: monospace;">${dLat.toFixed(6)}, ${dLon.toFixed(6)}</div>
            </div>
          `)
          .addTo(map);
      });

      olaMarkersRef.current.push(destMarker);
      bounds.extend([dLon, dLat]);
    }

    // 4. Live GPS Marker
    if (currentGPSLocation) {
      const gpsLat = currentGPSLocation.latitude;
      const gpsLng = currentGPSLocation.longitude;
      const gpsEl = document.createElement("div");
      gpsEl.style.width = "20px";
      gpsEl.style.height = "20px";
      gpsEl.style.borderRadius = "50%";
      gpsEl.style.backgroundColor = "#2563EB";
      gpsEl.style.border = "3px solid #ffffff";
      gpsEl.style.boxShadow = "0 0 12px rgba(37,99,235,0.7)";

      const gpsMarker = new maplibregl.Marker({ element: gpsEl })
        .setLngLat([gpsLng, gpsLat])
        .addTo(map);

      olaMarkersRef.current.push(gpsMarker);
      bounds.extend([gpsLng, gpsLat]);
    }

    // 5. Transfer markers
    if (!hideRouteLegs && legs.length > 1) {
      for (let i = 0; i < legs.length - 1; i++) {
        const cur = legs[i];
        const nxt = legs[i + 1];
        const curCoords = cur.decoded_coordinates || cur.path_coords || [];
        const xferPoint = curCoords.length > 0
          ? curCoords[curCoords.length - 1]
          : [cur.end_location?.latitude, cur.end_location?.longitude];

        if (xferPoint && xferPoint[0] && xferPoint[1]) {
          const xferEl = createPinDOM("#F59E0B", "⇄", `Transfer from ${cur.mode} to ${nxt.mode}`);
          const xferMarker = new maplibregl.Marker({ element: xferEl, anchor: "bottom" })
            .setLngLat([xferPoint[1], xferPoint[0]])
            .addTo(map);

          olaMarkersRef.current.push(xferMarker);
          bounds.extend([xferPoint[1], xferPoint[0]]);
        }
      }
    }

    // 6. BusPe-style Bus Route Overlay (when inspecting a bus route)
    if (selectedBusRouteDetail && selectedBusRouteDetail.polyline_coordinates.length >= 2) {
      const busLineCoords = selectedBusRouteDetail.polyline_coordinates.map((c) => [c[1], c[0]] as [number, number]);
      busLineCoords.forEach((c) => bounds.extend(c));
      const busSourceId = "buspe-route-source";
      const busLayerId = "buspe-route-line";
      try {
        map.addSource(busSourceId, {
          type: "geojson",
          data: {
            type: "Feature",
            geometry: { type: "LineString", coordinates: busLineCoords },
            properties: {},
          },
        });
        activeLegSourcesRef.current.push(busSourceId);
        // Single red bus-route line — no white casing to avoid double-line artefact
        map.addLayer({
          id: busLayerId,
          type: "line",
          source: busSourceId,
          layout: { "line-cap": "round", "line-join": "round" },
          paint: { "line-color": "#DC2626", "line-width": 5 },
        });
        activeLegLayersRef.current.push(busLayerId);
      } catch {}

      selectedBusRouteDetail.stops.forEach((stop) => {
        const stopPin = createPinDOM(
          stop.is_terminal ? "#DC2626" : "#F43F5E",
          String(stop.sequence),
          `${stop.sequence}. ${stop.name}`
        );
        const m = new maplibregl.Marker({ element: stopPin, anchor: "bottom" })
          .setLngLat([stop.longitude, stop.latitude])
          .addTo(map);
        m.getElement().addEventListener("click", (ev: MouseEvent) => {
          ev.stopPropagation();
          const busXferText =
            stop.bus_interchanges && stop.bus_interchanges.length > 0
              ? `<div style="margin-top:3px;color:#be123c;font-size:11px;font-weight:600;">🚌 Bus Interchange: ${stop.bus_interchanges.join(", ")}</div>`
              : "";
          const popup = new maplibregl.Popup({ offset: 28, closeButton: true })
            .setLngLat([stop.longitude, stop.latitude])
            .setHTML(`
              <div style="font-family: system-ui, sans-serif; padding: 4px; font-size: 12px; max-width: 240px;">
                <strong style="color: #be123c;">Stop ${stop.sequence}: ${stop.name}</strong>
                ${busXferText}
                ${stop.metro_interchange ? `<div style="margin-top:3px;color:#475569;font-size:10px;">🚇 Nearby Metro: ${stop.metro_interchange}</div>` : ""}
              </div>
            `)
            .addTo(map);
          olaPopupsRef.current.push(popup);
        });
        olaMarkersRef.current.push(m);
        bounds.extend([stop.longitude, stop.latitude]);
      });

      selectedBusRouteDetail.live_buses.forEach((bus) => {
        const el = createBusMarkerDOM(bus);
        const m = new maplibregl.Marker({ element: el })
          .setLngLat([bus.longitude, bus.latitude])
          .addTo(map);
        m.getElement().addEventListener("click", (ev: MouseEvent) => {
          ev.stopPropagation();
          const popup = new maplibregl.Popup({ offset: 14, closeButton: true })
            .setLngLat([bus.longitude, bus.latitude])
            .setHTML(`
              <div style="font-family: system-ui, sans-serif; padding: 4px; font-size: 12px;">
                <strong>🚌 ${bus.vehicle_id}</strong> (${bus.operator_type || "DTC"})<br/>
                <span style="color:#475569;">Speed: ${bus.speed_kmh} km/h · ~${bus.eta_minutes} min to ${bus.nearest_stop_name || "stop"}</span>
              </div>
            `)
            .addTo(map);
          olaPopupsRef.current.push(popup);
        });
        olaMarkersRef.current.push(m);
      });
    }

    // 6b. Selected Metro Line Overlay (when inspecting a single Metro line)
    if (selectedMetroLineDetail && selectedMetroLineDetail.polyline_coordinates.length >= 2) {
      const metroLineCoords = selectedMetroLineDetail.polyline_coordinates.map(
        (c) => [c[1], c[0]] as [number, number]
      );
      metroLineCoords.forEach((c) => bounds.extend(c));
      const metroSourceId = "metro-single-line-source";
      const metroCasingId = "metro-single-line-casing";
      const metroLayerId = "metro-single-line-layer";
      try {
        map.addSource(metroSourceId, {
          type: "geojson",
          data: {
            type: "Feature",
            geometry: { type: "LineString", coordinates: metroLineCoords },
            properties: {},
          },
        });
        activeLegSourcesRef.current.push(metroSourceId);
        map.addLayer({
          id: metroCasingId,
          type: "line",
          source: metroSourceId,
          layout: { "line-cap": "round", "line-join": "round" },
          paint: { "line-color": "#ffffff", "line-width": 8, "line-opacity": 0.9 },
        });
        activeLegLayersRef.current.push(metroCasingId);
        map.addLayer({
          id: metroLayerId,
          type: "line",
          source: metroSourceId,
          layout: { "line-cap": "round", "line-join": "round" },
          paint: { "line-color": selectedMetroLineDetail.color, "line-width": 5 },
        });
        activeLegLayersRef.current.push(metroLayerId);
      } catch {}

      selectedMetroLineDetail.stations.forEach((station) => {
        const hasXfer =
          station.interchanges.length > 0 || (station.walkway_interchanges?.length ?? 0) > 0;
        const el = document.createElement("div");
        el.style.cssText = `
          width: ${station.is_terminal ? 22 : hasXfer ? 16 : 11}px;
          height: ${station.is_terminal ? 22 : hasXfer ? 16 : 11}px;
          border-radius: 50%;
          background: ${station.is_terminal ? selectedMetroLineDetail.color : "#ffffff"};
          border: ${station.is_terminal ? "3px solid #ffffff" : hasXfer ? `3px solid #0f172a` : `2.5px solid ${selectedMetroLineDetail.color}`};
          box-shadow: 0 2px 6px rgba(0,0,0,0.28);
          display: flex;
          align-items: center;
          justify-content: center;
          color: #ffffff;
          font-size: 9px;
          font-weight: 700;
          font-family: system-ui, sans-serif;
          cursor: pointer;
        `;
        if (station.is_terminal) {
          el.textContent = station.sequence === 1 ? "S" : "E";
        }
        el.title = `${station.sequence}. ${station.name}`;

        const m = new maplibregl.Marker({ element: el })
          .setLngLat([station.longitude, station.latitude])
          .addTo(map);

        m.getElement().addEventListener("click", (ev: MouseEvent) => {
          ev.stopPropagation();
          const xferBadges = station.interchanges
            .map(
              (x) =>
                `<span style="display:inline-block;padding:1px 6px;border-radius:4px;background:${x.color};color:#fff;font-size:10px;font-weight:700;margin-right:4px;margin-top:2px;">Line ${x.line_code} · ${x.line_name}</span>`
            )
            .join("");
          const walkwayHtml = (station.walkway_interchanges || [])
            .map(
              (w) =>
                `<div style="margin-top:3px;color:${w.color};font-size:10px;font-weight:600;">Walkway → ${w.line_name} (${w.station_name})</div>`
            )
            .join("");
          const busHtml =
            station.nearby_bus_routes && station.nearby_bus_routes.length > 0
              ? `<div style="margin-top:3px;color:#be123c;font-size:10px;font-weight:600;">🚌 Buses: ${station.nearby_bus_routes.join(", ")}</div>`
              : "";
          const popup = new maplibregl.Popup({ offset: 16, closeButton: true })
            .setLngLat([station.longitude, station.latitude])
            .setHTML(`
              <div style="font-family: system-ui, sans-serif; padding: 4px; font-size: 12px; max-width: 250px;">
                <strong style="color:#0f172a;">${station.sequence}. ${station.name}</strong>
                <div style="color:${selectedMetroLineDetail.color};font-size:11px;font-weight:700;margin-top:2px;">${selectedMetroLineDetail.display_name}</div>
                ${xferBadges ? `<div style="margin-top:4px;">${xferBadges}</div>` : ""}
                ${walkwayHtml}
                ${busHtml}
              </div>
            `)
            .addTo(map);
          olaPopupsRef.current.push(popup);
        });
        olaMarkersRef.current.push(m);
        bounds.extend([station.longitude, station.latitude]);
      });
    }

    // 6c. Full Delhi NCR Metro Network Map Overlay (all lines + interchange hubs)
    if (showMetroNetworkMap && metroNetwork && metroNetwork.lines.length > 0) {
      const lineFeatures = metroNetwork.lines.map((line) => {
        const coords = line.polyline_coordinates.map((c) => [c[1], c[0]] as [number, number]);
        coords.forEach((c) => bounds.extend(c));
        return {
          type: "Feature" as const,
          geometry: { type: "LineString" as const, coordinates: coords },
          properties: {
            lineCode: line.line_code,
            lineName: line.line_name,
            displayName: line.display_name,
            color: line.color,
            stationCount: line.station_count,
            distanceKm: line.total_distance_km,
          },
        };
      });

      const stationFeatures = metroNetwork.lines.flatMap((line) =>
        line.stations.map((st) => ({
          type: "Feature" as const,
          geometry: { type: "Point" as const, coordinates: [st.longitude, st.latitude] },
          properties: {
            name: st.name,
            lineName: line.line_name,
            displayName: line.display_name,
            color: line.color,
            isInterchange: st.is_interchange,
            isTerminal: st.is_terminal,
          },
        }))
      );

      try {
        map.addSource("metro-network-lines-src", {
          type: "geojson",
          data: { type: "FeatureCollection", features: lineFeatures },
        });
        activeLegSourcesRef.current.push("metro-network-lines-src");

        map.addLayer({
          id: "metro-network-lines-casing",
          type: "line",
          source: "metro-network-lines-src",
          layout: { "line-cap": "round", "line-join": "round" },
          paint: { "line-color": "#ffffff", "line-width": 6, "line-opacity": 0.75 },
        });
        activeLegLayersRef.current.push("metro-network-lines-casing");

        map.addLayer({
          id: "metro-network-lines",
          type: "line",
          source: "metro-network-lines-src",
          layout: { "line-cap": "round", "line-join": "round" },
          paint: { "line-color": ["get", "color"], "line-width": 3.5 },
        });
        activeLegLayersRef.current.push("metro-network-lines");

        map.addSource("metro-network-stations-src", {
          type: "geojson",
          data: { type: "FeatureCollection", features: stationFeatures },
        });
        activeLegSourcesRef.current.push("metro-network-stations-src");

        map.addLayer({
          id: "metro-network-stations",
          type: "circle",
          source: "metro-network-stations-src",
          paint: {
            "circle-radius": ["case", ["get", "isInterchange"], 6, ["get", "isTerminal"], 5.5, 3.5],
            "circle-color": "#ffffff",
            "circle-stroke-color": ["case", ["get", "isInterchange"], "#0f172a", ["get", "color"]],
            "circle-stroke-width": ["case", ["get", "isInterchange"], 2.5, 2],
          },
        });
        activeLegLayersRef.current.push("metro-network-stations");
      } catch {}

      metroNetwork.interchange_hubs.forEach((hub) => {
        const el = document.createElement("div");
        el.style.cssText = `
          width: 14px;
          height: 14px;
          border-radius: 50%;
          background: #ffffff;
          border: 3px solid #0f172a;
          box-shadow: 0 2px 6px rgba(0,0,0,0.35);
          cursor: pointer;
        `;
        el.title = `${hub.name} Interchange (${hub.lines.map((l) => l.line_name).join(" · ")})`;
        const m = new maplibregl.Marker({ element: el })
          .setLngLat([hub.longitude, hub.latitude])
          .addTo(map);
        m.getElement().addEventListener("click", (ev: MouseEvent) => {
          ev.stopPropagation();
          const badges = hub.lines
            .map(
              (l) =>
                `<span style="display:inline-block;padding:1px 6px;border-radius:4px;background:${l.color};color:#fff;font-size:10px;font-weight:700;margin-right:4px;margin-top:3px;">Line ${l.line_code} · ${l.line_name}</span>`
            )
            .join("");
          const popup = new maplibregl.Popup({ offset: 14, closeButton: true })
            .setLngLat([hub.longitude, hub.latitude])
            .setHTML(`
              <div style="font-family: system-ui, sans-serif; padding: 4px; font-size: 12px; max-width: 250px;">
                <strong style="color:#0f172a;">🔀 ${hub.name}</strong>
                <div style="font-size:10px;color:#64748b;margin-top:1px;">Metro Interchange Hub</div>
                <div style="margin-top:4px;">${badges}</div>
              </div>
            `)
            .addTo(map);
          olaPopupsRef.current.push(popup);
        });
        olaMarkersRef.current.push(m);
      });
    }

    // 7. Live Buses Radar Overlay (One Delhi / BusPe live vehicle feed)
    if (showLiveBuses && liveBuses.length > 0) {
      liveBuses.forEach((bus) => {
        const el = createBusMarkerDOM(bus);
        const m = new maplibregl.Marker({ element: el })
          .setLngLat([bus.longitude, bus.latitude])
          .addTo(map);
        m.getElement().addEventListener("click", (ev: MouseEvent) => {
          ev.stopPropagation();
          const popup = new maplibregl.Popup({ offset: 14, closeButton: true })
            .setLngLat([bus.longitude, bus.latitude])
            .setHTML(`
              <div style="font-family: system-ui, sans-serif; padding: 4px; font-size: 12px;">
                <strong>🚌 ${bus.vehicle_id}</strong> (${bus.operator_type || "DTC"})<br/>
                <span style="color:#475569;">Speed: ${bus.speed_kmh} km/h · ETA ${bus.eta_minutes}m · ${bus.distance_meters}m away</span>
              </div>
            `)
            .addTo(map);
          olaPopupsRef.current.push(popup);
        });
        olaMarkersRef.current.push(m);
      });
    }

    // Fit map viewport smoothly to whole journey
    if (!bounds.isEmpty()) {
      map.fitBounds(bounds, {
        padding: { top: 64, bottom: 72, left: 60, right: 60 },
        maxZoom: 14,
        duration: 800,
      });
    }
  }, [
    selectedRoute,
    selectedBusRouteDetail,
    selectedMetroLineDetail,
    showMetroNetworkMap,
    metroNetwork,
    showLiveBuses,
    liveBuses,
    pickupLocation,
    destLocation,
    currentGPSLocation,
    clearOlaOverlays,
    setPickupLocation,
    setDestLocation,
  ]);

  // Fetch complete Metro network map when Metro Map overlay is active
  useEffect(() => {
    if (!showMetroNetworkMap || metroNetwork) return;
    let cancelled = false;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      setMetroNetworkLoading(true);
      getMetroNetworkMap(controller.signal)
        .then((data) => {
          if (!cancelled) {
            setMetroNetwork(data);
            setMetroNetworkLoading(false);
          }
        })
        .catch(() => {
          if (!cancelled) setMetroNetworkLoading(false);
        });
    }, 0);
    return () => {
      cancelled = true;
      controller.abort();
      clearTimeout(timer);
    };
  }, [showMetroNetworkMap, metroNetwork]);

  // Fetch live OTD buses when Live Buses toggle is active
  useEffect(() => {
    if (!showLiveBuses) return;
    let cancelled = false;
    setLiveBusesLoading(true);
    const lat = pickupLocation?.latitude ?? 28.6328;
    const lon = pickupLocation?.longitude ?? 77.2197;
    getLiveBuses(lat, lon, 4.5, 25)
      .then((items) => {
        if (!cancelled) {
          setLiveBuses(items);
          setLiveBusesLoading(false);
        }
      })
      .catch(() => {
        if (!cancelled) setLiveBusesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [showLiveBuses, pickupLocation]);

  // Render Leaflet fallback layers when active
  useEffect(() => {
    if (mapEngine !== "leaflet" || !leafletMapRef.current || !leafletLayersRef.current) return;
    const lmap = leafletMapRef.current;
    const group = leafletLayersRef.current;
    group.clearLayers();
    const latLngs: L.LatLngExpression[] = [];

    const legs = getLegs(selectedRoute);
    const isInspectingBusRoute = Boolean(
      selectedBusRouteDetail && selectedBusRouteDetail.polyline_coordinates.length >= 2
    );
    const isInspectingMetroLine = Boolean(
      selectedMetroLineDetail && selectedMetroLineDetail.polyline_coordinates.length >= 2
    );
    const isInspectingNetwork = Boolean(showMetroNetworkMap && metroNetwork);
    const hideRouteLegs = isInspectingBusRoute || isInspectingMetroLine || isInspectingNetwork;

    if (!hideRouteLegs) {
      legs.forEach((leg) => {
        const coords = leg.decoded_coordinates || leg.path_coords || [];
        if (coords.length >= 2) {
          const lineColor = getSegmentColor(leg.mode, leg.line_color);
          L.polyline(coords as L.LatLngExpression[], {
            color: lineColor,
            weight: leg.mode === "WALK" ? 4 : 5,
            dashArray: leg.mode === "WALK" ? "6,6" : undefined,
          }).addTo(group);
          coords.forEach((c) => latLngs.push(c));
        }
      });
    }

    if (selectedBusRouteDetail && selectedBusRouteDetail.polyline_coordinates.length >= 2) {
      L.polyline(selectedBusRouteDetail.polyline_coordinates as L.LatLngExpression[], {
        color: "#DC2626",
        weight: 5,
      }).addTo(group);
      selectedBusRouteDetail.stops.forEach((stop) => {
        const busXferText =
          stop.bus_interchanges && stop.bus_interchanges.length > 0
            ? `<br/><span style="color:#be123c;font-size:11px;">🚌 Bus Interchange: ${stop.bus_interchanges.join(", ")}</span>`
            : "";
        const metroText = stop.metro_interchange
          ? `<br/><span style="color:#475569;font-size:10px;">🚇 Nearby Metro: ${stop.metro_interchange}</span>`
          : "";
        L.circleMarker([stop.latitude, stop.longitude], {
          radius: stop.is_terminal ? 7 : 5,
          color: "#be123c",
          fillColor: "#fff",
          fillOpacity: 1,
        })
          .bindPopup(`<b>Stop ${stop.sequence}: ${stop.name}</b>${busXferText}${metroText}`)
          .addTo(group);
        latLngs.push([stop.latitude, stop.longitude]);
      });
      selectedBusRouteDetail.live_buses.forEach((bus) => {
        L.circleMarker([bus.latitude, bus.longitude], {
          radius: 6,
          color: "#ffffff",
          fillColor: bus.operator_type === "CLUSTER" ? "#EA580C" : "#16A34A",
          fillOpacity: 0.95,
        })
          .bindPopup(`🚌 ${bus.vehicle_id} (${bus.speed_kmh} km/h)`)
          .addTo(group);
      });
    }

    if (selectedMetroLineDetail && selectedMetroLineDetail.polyline_coordinates.length >= 2) {
      L.polyline(selectedMetroLineDetail.polyline_coordinates as L.LatLngExpression[], {
        color: selectedMetroLineDetail.color,
        weight: 5,
      }).addTo(group);
      selectedMetroLineDetail.stations.forEach((st) => {
        const hasXfer = st.interchanges.length > 0 || (st.walkway_interchanges?.length ?? 0) > 0;
        const xferHtml = st.interchanges.length
          ? `<br/><span style="color:#1e40af;font-size:11px;">Interchange: ${st.interchanges.map((x) => x.line_name).join(", ")}</span>`
          : "";
        L.circleMarker([st.latitude, st.longitude], {
          radius: st.is_terminal ? 7 : hasXfer ? 6 : 4,
          color: hasXfer ? "#0f172a" : selectedMetroLineDetail.color,
          fillColor: st.is_terminal ? selectedMetroLineDetail.color : "#fff",
          fillOpacity: 1,
          weight: hasXfer ? 2.5 : 2,
        })
          .bindPopup(`<b>${st.sequence}. ${st.name}</b><br/>${selectedMetroLineDetail.display_name}${xferHtml}`)
          .addTo(group);
        latLngs.push([st.latitude, st.longitude]);
      });
    }

    if (showMetroNetworkMap && metroNetwork) {
      metroNetwork.lines.forEach((line) => {
        if (line.polyline_coordinates.length >= 2) {
          L.polyline(line.polyline_coordinates as L.LatLngExpression[], {
            color: line.color,
            weight: 3.5,
          })
            .bindPopup(`<b>Line ${line.line_code} · ${line.display_name}</b><br/>${line.station_count} stations · ${line.total_distance_km} km`)
            .addTo(group);
          line.polyline_coordinates.forEach((c) => latLngs.push(c));
        }
        line.stations.forEach((st) => {
          L.circleMarker([st.latitude, st.longitude], {
            radius: st.is_interchange ? 5 : 3,
            color: st.is_interchange ? "#0f172a" : line.color,
            fillColor: "#ffffff",
            fillOpacity: 1,
            weight: st.is_interchange ? 2 : 1.5,
          })
            .bindPopup(`<b>${st.name}</b><br/>${line.display_name}`)
            .addTo(group);
        });
      });
    }

    if (showLiveBuses) {
      liveBuses.forEach((bus) => {
        L.circleMarker([bus.latitude, bus.longitude], {
          radius: 6,
          color: "#ffffff",
          fillColor: bus.operator_type === "CLUSTER" ? "#EA580C" : "#16A34A",
          fillOpacity: 0.95,
        })
          .bindPopup(`🚌 ${bus.vehicle_id} · ETA ${bus.eta_minutes}m`)
          .addTo(group);
        if (legs.length === 0 && !hideRouteLegs) {
          latLngs.push([bus.latitude, bus.longitude]);
        }
      });
    }

    if (pickupLocation && legs.length === 0 && !hideRouteLegs) {
      L.circleMarker([pickupLocation.latitude, pickupLocation.longitude], {
        radius: 7,
        color: "#ffffff",
        fillColor: "#10B981",
        fillOpacity: 1,
      })
        .bindPopup(`<b>Pickup:</b> ${pickupLocation.name}`)
        .addTo(group);
      latLngs.push([pickupLocation.latitude, pickupLocation.longitude]);
    }
    if (destLocation && legs.length === 0 && !hideRouteLegs) {
      L.circleMarker([destLocation.latitude, destLocation.longitude], {
        radius: 7,
        color: "#ffffff",
        fillColor: "#EF4444",
        fillOpacity: 1,
      })
        .bindPopup(`<b>Destination:</b> ${destLocation.name}`)
        .addTo(group);
      latLngs.push([destLocation.latitude, destLocation.longitude]);
    }

    if (latLngs.length > 0) {
      lmap.fitBounds(L.latLngBounds(latLngs), { padding: [40, 40] });
    }
  }, [mapEngine, leafletReady, selectedRoute, selectedBusRouteDetail, selectedMetroLineDetail, showMetroNetworkMap, metroNetwork, showLiveBuses, liveBuses, pickupLocation, destLocation]);

  // ─── Lifecycle Effects ────────────────────────────────────────────────────
  useEffect(() => {
    if (mapEngine === "olamaps") {
      initOlaMap();
    } else {
      initLeafletMap();
    }
  }, [mapEngine, initOlaMap, initLeafletMap]);

  // Render route when selectedRoute changes or map finishes loading
  useEffect(() => {
    if (mapEngine === "olamaps" && olaMapRef.current && mapLoaded) {
      // If style is still loading, wait for 'styledata' event
      if (!olaMapRef.current.isStyleLoaded()) {
        olaMapRef.current.once("styledata", () => {
          renderOlaRoute();
        });
      } else {
        renderOlaRoute();
      }
    }
  }, [mapEngine, mapLoaded, selectedRoute, renderOlaRoute]);

  // Theme change
  useEffect(() => {
    let isCancelled = false;
    if (olaMapRef.current && mapEngine === "olamaps") {
      getOlaMapsStyleObject(mapTheme).then((styleObj) => {
        if (!isCancelled && olaMapRef.current) {
          olaMapRef.current.setStyle(styleObj);
          olaMapRef.current.once("styledata", () => {
            renderOlaRoute();
          });
        }
      });
    }
    return () => {
      isCancelled = true;
    };
  }, [mapTheme, mapEngine, renderOlaRoute]);

  // Adapt map canvas to parent container sizing
  useEffect(() => {
    const handleResize = () => {
      olaMapRef.current?.resize();
      leafletMapRef.current?.invalidateSize();
    };
    window.addEventListener("resize", handleResize);
    const timer = setTimeout(() => {
      olaMapRef.current?.resize();
      leafletMapRef.current?.invalidateSize();
    }, 200);
    return () => {
      window.removeEventListener("resize", handleResize);
      clearTimeout(timer);
    };
  }, [mapEngine]);

  // Center on current position or route
  const handleRecenter = () => {
    if (mapEngine === "leaflet" && leafletMapRef.current) {
      const target = currentGPSLocation || pickupLocation;
      if (target) {
        leafletMapRef.current.setView([target.latitude, target.longitude], 14);
      } else {
        leafletMapRef.current.setView([28.6139, 77.209], 12);
      }
      return;
    }
    if (olaMapRef.current) {
      if (currentGPSLocation) {
        olaMapRef.current.flyTo({
          center: [currentGPSLocation.longitude, currentGPSLocation.latitude],
          zoom: 14,
          duration: 600,
        });
      } else if (pickupLocation) {
        olaMapRef.current.flyTo({
          center: [pickupLocation.longitude, pickupLocation.latitude],
          zoom: 14,
          duration: 600,
        });
      }
    }
  };

  return (
    <div className="relative w-full h-full flex flex-col bg-slate-100 overflow-hidden select-none">
      {/* ── Mode Legends Strip ────────────────────────────────────────────── */}
      <div className="px-4 py-2 bg-white/95 backdrop-blur-md border-b border-slate-200 flex items-center gap-3 sm:gap-4 text-xs text-slate-600 z-10 shrink-0 overflow-x-auto whitespace-nowrap scrollbar-none">
        <div className="flex items-center gap-1.5">
          <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 inline-block ring-1 ring-white"></span>
          <span>Pickup</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="w-2.5 h-2.5 rounded-full bg-rose-500 inline-block ring-1 ring-white"></span>
          <span>Destination</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="w-2.5 h-2.5 rounded-full bg-amber-400 inline-block ring-1 ring-white"></span>
          <span>Transfer</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="w-4 h-1 bg-[#2563EB] rounded inline-block"></span>
          <span className="font-medium text-blue-700">Metro</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="w-4 h-1 bg-[#0D9488] rounded inline-block"></span>
          <span className="font-medium text-teal-700">Cab / Auto</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="w-4 h-1 bg-[#9333EA] rounded inline-block"></span>
          <span className="font-medium text-purple-700">Bike</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="w-4 border-t-2 border-dashed border-[#EA580C] inline-block"></span>
          <span className="font-medium text-amber-700">Walking</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="w-4 h-1 bg-[#DC2626] rounded inline-block"></span>
          <span className="font-medium text-rose-700">Bus</span>
        </div>
      </div>

      {/* ── Map Canvas Container ─────────────────────────────────────────── */}
      <div className="relative flex-1 w-full min-h-0 isolate">
        {/* ── Floating Controls Bar (floats neatly inside map canvas below legend) ── */}
        <div className="absolute top-3 left-3 z-[1100] flex items-center gap-1.5 bg-white/95 backdrop-blur-md p-1 rounded-xl shadow-md border border-slate-200 text-xs">
          {/* Map Engine Switch Badge (Ola Maps <-> OpenStreetMap Leaflet) */}
          <button
            onClick={() => setMapEngine(mapEngine === "olamaps" ? "leaflet" : "olamaps")}
            title="Switch between Ola Maps Vector and OpenStreetMap (Leaflet)"
            className="flex items-center gap-1 px-2 py-1 bg-teal-50 text-teal-800 rounded-lg font-semibold text-[11px] border border-teal-200 hover:bg-teal-100 transition cursor-pointer"
          >
            <Compass className="w-3.5 h-3.5 text-teal-600" />
            <span>{mapEngine === "olamaps" ? "Ola Maps Vector" : "OpenStreetMap"}</span>
          </button>

          {/* Theme Toggle (Light / Dark) */}
          <button
            onClick={() => setMapTheme(mapTheme === "roadmap" ? "dark" : "roadmap")}
            title={`Switch to ${mapTheme === "roadmap" ? "Dark" : "Light"} Map`}
            className="p-1.5 rounded-lg text-slate-600 hover:text-slate-900 hover:bg-slate-100 transition"
          >
            {mapTheme === "dark" ? <Sun className="w-4 h-4 text-amber-500" /> : <Moon className="w-4 h-4 text-slate-600" />}
          </button>

          {/* Recenter Button */}
          <button
            onClick={handleRecenter}
            title="Center on Pickup / GPS Location"
            className="p-1.5 rounded-lg text-slate-600 hover:text-slate-900 hover:bg-slate-100 transition cursor-pointer"
          >
            <Crosshair className="w-4 h-4 text-slate-600" />
          </button>

          {/* Delhi Metro Network Map Toggle */}
          <button
            onClick={() => setShowMetroNetworkMap(!showMetroNetworkMap)}
            title="Show interactive Delhi Metro Network Map (all lines & interchanges)"
            className={`flex items-center gap-1 px-2.5 py-1 rounded-lg font-semibold text-[11px] border transition cursor-pointer ${
              showMetroNetworkMap
                ? "bg-blue-600 text-white border-blue-600"
                : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
            }`}
          >
            {metroNetworkLoading ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Train className="w-3.5 h-3.5" />
            )}
            <span>{showMetroNetworkMap ? "Metro Map On" : "Metro Map"}</span>
          </button>

          {/* Live OTD Buses Toggle */}
          <button
            onClick={() => setShowLiveBuses((prev) => !prev)}
            title="Show live DTC & Cluster buses from Delhi OTD"
            className={`flex items-center gap-1 px-2.5 py-1 rounded-lg font-semibold text-[11px] border transition cursor-pointer ${
              showLiveBuses
                ? "bg-emerald-600 text-white border-emerald-600"
                : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
            }`}
          >
            {liveBusesLoading ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Bus className="w-3.5 h-3.5" />
            )}
            <span>{showLiveBuses ? `Live Buses (${liveBuses.length})` : "Live Buses"}</span>
          </button>
        </div>

        {/* Active Metro Line Banner */}
        {selectedMetroLineDetail && (
          <div className="absolute bottom-4 left-3 z-[1100] flex items-center gap-2 bg-white/95 backdrop-blur-md px-3 py-1.5 rounded-xl shadow-md border border-blue-200 text-xs">
            <span
              className="px-2 py-0.5 rounded text-white font-bold"
              style={{ backgroundColor: selectedMetroLineDetail.color }}
            >
              Line {selectedMetroLineDetail.line_code} · {selectedMetroLineDetail.line_name}
            </span>
            <span className="font-semibold text-slate-800 max-w-[180px] truncate">
              {selectedMetroLineDetail.corridor_label}
            </span>
            <button
              onClick={() => setShowMetroNetworkMap(true)}
              className="px-2 py-0.5 rounded-lg bg-blue-50 text-blue-700 hover:bg-blue-100 font-semibold text-[11px] cursor-pointer"
            >
              All Lines
            </button>
            <button
              onClick={() => setSelectedMetroLineDetail(null)}
              className="p-0.5 rounded-full text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
              title="Clear Metro Line Overlay"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {/* Active Full Metro Network Map Legend */}
        {showMetroNetworkMap && metroNetwork && (
          <div className="absolute bottom-3 left-3 right-3 z-[1100] bg-white/95 backdrop-blur-md px-3 py-2 rounded-xl shadow-md border border-blue-200 flex items-center justify-between gap-2 flex-wrap text-[11px]">
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="font-bold text-slate-800 mr-1">
                Delhi NCR Metro ({metroNetwork.total_lines} lines · {metroNetwork.total_stations} stns):
              </span>
              {metroNetwork.lines.map((line) => (
                <button
                  key={line.line_name}
                  type="button"
                  onClick={() => openMetroRouteExplorer(line.line_name)}
                  className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-slate-50 hover:bg-slate-100 border border-slate-200 font-semibold text-slate-700 cursor-pointer"
                  title={`Inspect ${line.display_name}`}
                >
                  <span
                    className="w-2.5 h-2.5 rounded-full shrink-0"
                    style={{ backgroundColor: line.color }}
                  />
                  <span>{line.line_name}</span>
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setShowMetroNetworkMap(false)}
              className="p-1 rounded-full text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer shrink-0"
              title="Close Full Metro Map"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {/* Active BusPe Route Banner */}
        {selectedBusRouteDetail && (
          <div className="absolute bottom-4 left-3 z-[1100] flex items-center gap-2 bg-white/95 backdrop-blur-md px-3 py-1.5 rounded-xl shadow-md border border-rose-200 text-xs">
            <span className="px-2 py-0.5 rounded bg-rose-600 text-white font-bold">
              Bus {selectedBusRouteDetail.route_number}
            </span>
            <span className="font-semibold text-slate-800 max-w-[180px] truncate">
              {selectedBusRouteDetail.name}
            </span>
            <button
              onClick={() => setSelectedBusRouteDetail(null)}
              className="p-0.5 rounded-full text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
              title="Clear Bus Route Overlay"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}
        {/* Ola Maps WebGL vector div */}
        <div
          ref={mapContainerRef}
          className={`relative z-0 w-full h-full ${mapEngine === "olamaps" ? "block" : "hidden"}`}
        />

        {/* Leaflet fallback div */}
        <div
          ref={leafletContainerRef}
          className={`relative z-0 w-full h-full ${mapEngine === "leaflet" ? "block" : "hidden"}`}
        />

        {/* Loading spinner overlay */}
        {mapEngine === "olamaps" && !mapLoaded && (
          <div className="absolute inset-0 bg-white/70 backdrop-blur-xs flex items-center justify-center z-[1150]">
            <div className="flex flex-col items-center gap-2">
              <Loader2 className="w-7 h-7 text-teal-700 animate-spin" />
              <span className="text-xs font-medium text-slate-600">Loading Ola Maps vector tiles…</span>
            </div>
          </div>
        )}

        {/* Empty state */}
        {!selectedRoute && !selectedBusRouteDetail && !selectedMetroLineDetail && !showMetroNetworkMap && !showLiveBuses && (
          <div className="absolute inset-0 flex items-center justify-center pointer-events-none z-[1050]">
            <div className="bg-white/90 backdrop-blur-xs rounded-2xl px-6 py-4 border border-slate-200 shadow text-center">
              <Layers className="w-7 h-7 text-slate-300 mx-auto mb-2" />
              <p className="text-xs font-medium text-slate-500">
                Select a route card to visualize every individual leg on Ola Maps
              </p>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
