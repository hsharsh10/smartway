import { create } from "zustand";
import {
  SearchRequest,
  SearchResponse,
  RouteOption,
  RoutePriority,
  TravelModeFilter,
  StandardizedLocation,
  BusRouteDetail,
  MetroLineDetail,
} from "../types";
import { checkBackendHealth, searchRoutes } from "../api/client";
import { generateSampleRoutes } from "../services/sampleRoutes";
import { fetchOlaLiveDirections } from "../services/olaMaps";

const routeSearchCache = new Map<string, { expiresAt: number; result: SearchResponse }>();
let routeSearchInFlight: { key: string; promise: Promise<SearchResponse> } | null = null;
let routeSearchAbortController: AbortController | null = null;
let routeSearchRequestId = 0;

interface LiveDataStatus {
  backendOnline: boolean;
  googleMapsReady: boolean;
  olaMapsReady: boolean;
  lastFetchedAt: string | null;
  liveTravelTimeMin: number | null;
  liveTravelDistanceKm: number | null;
}

export const defaultPickupLocation: StandardizedLocation = {
  name: "Connaught Place",
  formatted_address: "Connaught Place, New Delhi, Delhi 110001, India",
  latitude: 28.6328,
  longitude: 77.2197,
  source: "MANUAL_ADDRESS",
};

export const defaultDestLocation: StandardizedLocation = {
  name: "Karol Bagh",
  formatted_address: "Karol Bagh, New Delhi, Delhi 110005, India",
  latitude: 28.6443,
  longitude: 77.1903,
  source: "MANUAL_ADDRESS",
};

interface MobilityState {
  searchQuery: SearchRequest;
  searchResult: SearchResponse | null;
  selectedRoute: RouteOption | null;
  isLoading: boolean;
  error: string | null;
  showPreferencesModal: boolean;
  showMetricsModal: boolean;
  showBusExplorerModal: boolean;
  busExplorerQuery: string;
  selectedBusRouteDetail: BusRouteDetail | null;
  showMetroExplorerModal: boolean;
  metroExplorerQuery: string;
  selectedMetroLineDetail: MetroLineDetail | null;
  showMetroNetworkMap: boolean;
  activePriorityTab: RoutePriority;
  activeView: "cards" | "map";
  hasSearched: boolean;
  locationError: string | null;
  liveData: LiveDataStatus;

  // Single Source of Truth for Dynamic Locations
  pickupLocation: StandardizedLocation | null;
  destLocation: StandardizedLocation | null;
  currentGPSLocation: StandardizedLocation | null;
  isPickerOpen: boolean;
  pickerTarget: "origin" | "dest";

  // Actions
  setSearchQuery: (query: Partial<SearchRequest>) => void;
  setPickupLocation: (loc: StandardizedLocation) => void;
  setDestLocation: (loc: StandardizedLocation) => void;
  clearPickupLocation: () => void;
  clearDestLocation: () => void;
  setCurrentGPSLocation: (loc: StandardizedLocation | null) => void;
  openLocationPicker: (target: "origin" | "dest") => void;
  closeLocationPicker: () => void;
  setSelectedRoute: (route: RouteOption | null) => void;
  setShowPreferencesModal: (show: boolean) => void;
  setShowMetricsModal: (show: boolean) => void;
  openBusRouteExplorer: (routeNumber?: string) => void;
  setShowBusExplorerModal: (show: boolean) => void;
  setSelectedBusRouteDetail: (detail: BusRouteDetail | null) => void;
  openMetroRouteExplorer: (lineOrStation?: string) => void;
  setShowMetroExplorerModal: (show: boolean) => void;
  setSelectedMetroLineDetail: (detail: MetroLineDetail | null) => void;
  setShowMetroNetworkMap: (show: boolean) => void;
  setActivePriorityTab: (priority: RoutePriority) => void;
  setActiveView: (view: "cards" | "map") => void;
  setModePreference: (mode: TravelModeFilter) => void;
  setLocationError: (err: string | null) => void;
  executeSearch: () => Promise<void>;
  swapLocations: () => void;
  clearSearch: () => void;
  loadSampleRoute: (sample?: "connaught_karol" | "cp_cybercity") => void;
  fetchLiveGoogleData: () => Promise<void>;
  checkBackendStatus: (signal?: AbortSignal) => Promise<boolean>;
}

const defaultQuery: SearchRequest = {
  origin_name: "",
  origin_lat: undefined,
  origin_lon: undefined,
  pickup: undefined,
  dest_name: "",
  dest_lat: undefined,
  dest_lon: undefined,
  destination: undefined,
  travel_date: "12-11-2026",
  travel_time: "12:39",
  passenger_count: 1,
  mode_preference: "all",
  priority: "best_overall",
  max_walking_meters: 1500,
  max_budget_inr: 600,
  has_smart_card: true,
  pink_pass: false,
  wheelchair_accessible: false,
};

const defaultLiveData: LiveDataStatus = {
  backendOnline: false,
  googleMapsReady: true,
  olaMapsReady: true,
  lastFetchedAt: null,
  liveTravelTimeMin: null,
  liveTravelDistanceKm: null,
};

export const useMobilityStore = create<MobilityState>((set, get) => ({
  searchQuery: defaultQuery,
  searchResult: null,
  selectedRoute: null,
  isLoading: false,
  error: null,
  showPreferencesModal: false,
  showMetricsModal: false,
  showBusExplorerModal: false,
  busExplorerQuery: "",
  selectedBusRouteDetail: null,
  showMetroExplorerModal: false,
  metroExplorerQuery: "",
  selectedMetroLineDetail: null,
  showMetroNetworkMap: false,
  activePriorityTab: "best_overall",
  activeView: "cards",
  hasSearched: false,
  locationError: null,
  liveData: defaultLiveData,

  // Empty initial state matching clean entry view
  pickupLocation: null,
  destLocation: null,
  currentGPSLocation: null,
  isPickerOpen: false,
  pickerTarget: "origin",

  setSearchQuery: (queryUpdate) =>
    set((state) => ({
      searchQuery: { ...state.searchQuery, ...queryUpdate },
    })),

  setPickupLocation: (loc) => {
    // Primary display is ALWAYS the full formatted address
    const fullAddress = loc.formatted_address || loc.name || "Selected Pickup";
    set((state) => ({
      pickupLocation: loc,
      searchQuery: {
        ...state.searchQuery,
        origin_name: fullAddress,
        origin_lat: loc.latitude,
        origin_lon: loc.longitude,
        pickup: loc,
      },
      locationError: null,
    }));
    get().executeSearch();
  },

  setDestLocation: (loc) => {
    // Primary display is ALWAYS the full formatted address
    const fullAddress = loc.formatted_address || loc.name || "Selected Destination";
    set((state) => ({
      destLocation: loc,
      searchQuery: {
        ...state.searchQuery,
        dest_name: fullAddress,
        dest_lat: loc.latitude,
        dest_lon: loc.longitude,
        destination: loc,
      },
      locationError: null,
    }));
    get().executeSearch();
  },

  clearPickupLocation: () => {
    set((state) => ({
      pickupLocation: null,
      searchQuery: {
        ...state.searchQuery,
        origin_name: "",
        origin_lat: undefined,
        origin_lon: undefined,
        pickup: undefined,
      },
      locationError: null,
    }));
  },

  clearDestLocation: () => {
    set((state) => ({
      destLocation: null,
      searchQuery: {
        ...state.searchQuery,
        dest_name: "",
        dest_lat: undefined,
        dest_lon: undefined,
        destination: undefined,
      },
      locationError: null,
    }));
  },

  setCurrentGPSLocation: (loc) => set({ currentGPSLocation: loc }),
  openLocationPicker: (target) => set({ isPickerOpen: true, pickerTarget: target }),
  closeLocationPicker: () => set({ isPickerOpen: false }),

  setSelectedRoute: (route) =>
    set({ selectedRoute: route, selectedBusRouteDetail: null, selectedMetroLineDetail: null }),
  setShowPreferencesModal: (show) => set({ showPreferencesModal: show }),
  setShowMetricsModal: (show) => set({ showMetricsModal: show }),
  openBusRouteExplorer: (routeNumber) =>
    set({ showBusExplorerModal: true, busExplorerQuery: routeNumber || "" }),
  setShowBusExplorerModal: (show) => set({ showBusExplorerModal: show }),
  setSelectedBusRouteDetail: (detail) =>
    set({
      selectedBusRouteDetail: detail,
      ...(detail ? { selectedMetroLineDetail: null, showMetroNetworkMap: false } : {}),
    }),
  openMetroRouteExplorer: (lineOrStation) =>
    set({ showMetroExplorerModal: true, metroExplorerQuery: lineOrStation || "" }),
  setShowMetroExplorerModal: (show) => set({ showMetroExplorerModal: show }),
  setSelectedMetroLineDetail: (detail) =>
    set({
      selectedMetroLineDetail: detail,
      ...(detail ? { selectedBusRouteDetail: null, showMetroNetworkMap: false } : {}),
    }),
  setShowMetroNetworkMap: (show) =>
    set({
      showMetroNetworkMap: show,
      ...(show ? { selectedMetroLineDetail: null, selectedBusRouteDetail: null } : {}),
    }),
  setActiveView: (view) => set({ activeView: view }),
  setLocationError: (err) => set({ locationError: err }),

  setActivePriorityTab: (priority) => {
    set((state) => ({
      activePriorityTab: priority,
      searchQuery: { ...state.searchQuery, priority },
    }));
    get().executeSearch();
  },

  setModePreference: (mode) => {
    set((state) => ({
      searchQuery: { ...state.searchQuery, mode_preference: mode },
    }));
    get().executeSearch();
  },

  swapLocations: () => {
    const q = get().searchQuery;
    const pLoc = get().pickupLocation;
    const dLoc = get().destLocation;

    const newPickup = dLoc;
    const newDest = pLoc;

    const newOriginName = newPickup
      ? newPickup.formatted_address || newPickup.name
      : q.dest_name;
    const newDestName = newDest
      ? newDest.formatted_address || newDest.name
      : q.origin_name;

    set({
      pickupLocation: newPickup,
      destLocation: newDest,
      searchQuery: {
        ...q,
        origin_name: newOriginName,
        origin_lat: newPickup?.latitude ?? q.dest_lat,
        origin_lon: newPickup?.longitude ?? q.dest_lon,
        dest_name: newDestName,
        dest_lat: newDest?.latitude ?? q.origin_lat,
        dest_lon: newDest?.longitude ?? q.origin_lon,
        pickup: newPickup || undefined,
        destination: newDest || undefined,
      },
      locationError: null,
    });
    get().executeSearch();
  },

  clearSearch: () => {
    set((state) => ({
      pickupLocation: null,
      destLocation: null,
      searchQuery: {
        ...state.searchQuery,
        origin_name: "",
        origin_lat: undefined,
        origin_lon: undefined,
        pickup: undefined,
        dest_name: "",
        dest_lat: undefined,
        dest_lon: undefined,
        destination: undefined,
      },
      searchResult: null,
      selectedRoute: null,
      hasSearched: false,
      locationError: null,
      liveData: defaultLiveData,
    }));
  },

  loadSampleRoute: (sample = "connaught_karol") => {
    if (sample === "connaught_karol") {
      set({
        pickupLocation: defaultPickupLocation,
        destLocation: defaultDestLocation,
        searchQuery: {
          ...defaultQuery,
          origin_name: defaultPickupLocation.formatted_address,
          origin_lat: defaultPickupLocation.latitude,
          origin_lon: defaultPickupLocation.longitude,
          pickup: defaultPickupLocation,
          dest_name: defaultDestLocation.formatted_address,
          dest_lat: defaultDestLocation.latitude,
          dest_lon: defaultDestLocation.longitude,
          destination: defaultDestLocation,
          travel_time: "12:39",
          mode_preference: "all",
        },
        hasSearched: true,
        locationError: null,
      });
    } else {
      const cyberHubLoc: StandardizedLocation = {
        name: "DLF Cyber City, Phase 2 Gurugram",
        formatted_address: "DLF Cyber City, DLF Phase 2, Sector 24, Gurugram, Haryana 122002, India",
        latitude: 28.4967,
        longitude: 77.0903,
        source: "PLACES_AUTOCOMPLETE",
      };
      set({
        pickupLocation: defaultPickupLocation,
        destLocation: cyberHubLoc,
        searchQuery: {
          ...defaultQuery,
          origin_name: defaultPickupLocation.formatted_address,
          origin_lat: defaultPickupLocation.latitude,
          origin_lon: defaultPickupLocation.longitude,
          pickup: defaultPickupLocation,
          dest_name: cyberHubLoc.formatted_address,
          dest_lat: cyberHubLoc.latitude,
          dest_lon: cyberHubLoc.longitude,
          destination: cyberHubLoc,
          travel_time: "12:39",
          mode_preference: "all",
        },
        hasSearched: true,
        locationError: null,
      });
    }
    get().executeSearch();
  },

  // ── Live Ola Maps Traffic Data Fetch ─────────────────────────────────────
  fetchLiveGoogleData: async () => {
    const q = get().searchQuery;
    const oLat = get().pickupLocation?.latitude ?? q.origin_lat;
    const oLon = get().pickupLocation?.longitude ?? q.origin_lon;
    const dLat = get().destLocation?.latitude ?? q.dest_lat;
    const dLon = get().destLocation?.longitude ?? q.dest_lon;

    if (!oLat || !dLat || !oLon || !dLon) return;

    try {
      // Live traffic directions directly via Ola Maps Directions API
      const olaResult = await fetchOlaLiveDirections(oLat, oLon, dLat, dLon, "driving");
      if (olaResult) {
        set((state) => ({
          liveData: {
            ...state.liveData,
            olaMapsReady: true,
            googleMapsReady: true,
            lastFetchedAt: new Date().toLocaleTimeString("en-IN"),
            liveTravelTimeMin: Math.round(olaResult.durationSeconds / 60),
            liveTravelDistanceKm: parseFloat((olaResult.distanceMeters / 1000).toFixed(1)),
          },
        }));
      }
    } catch {
      // silently ignore live data errors — UI still functions with ML predictions
    }
  },

  // ── Main Route Search ────────────────────────────────────────────────────
  executeSearch: async () => {
    const requestId = ++routeSearchRequestId;
    const query = get().searchQuery;
    const pLoc = get().pickupLocation;
    const dLoc = get().destLocation;

    const originName = pLoc?.formatted_address || query.origin_name;
    const destName = dLoc?.formatted_address || query.dest_name;

    if (!originName || !destName) {
      set({ hasSearched: false, searchResult: null });
      return;
    }

    const oLat = pLoc?.latitude ?? query.origin_lat;
    const oLon = pLoc?.longitude ?? query.origin_lon;
    const dLat = dLoc?.latitude ?? query.dest_lat;
    const dLon = dLoc?.longitude ?? query.dest_lon;

    // Strict coordinate validation
    if (
      oLat === undefined || oLon === undefined ||
      dLat === undefined || dLon === undefined ||
      isNaN(oLat) || isNaN(oLon) || isNaN(dLat) || isNaN(dLon) ||
      oLat < -90 || oLat > 90 || oLon < -180 || oLon > 180 ||
      dLat < -90 || dLat > 90 || dLon < -180 || dLon > 180
    ) {
      set({ locationError: "Please select valid pickup and destination locations with verified coordinates." });
      return;
    }

    const fullPayload: SearchRequest = {
      ...query,
      origin_name: originName,
      origin_lat: oLat,
      origin_lon: oLon,
      pickup: pLoc || undefined,
      dest_name: destName,
      dest_lat: dLat,
      dest_lon: dLon,
      destination: dLoc || undefined,
    };

    set({ isLoading: true, error: null, locationError: null, hasSearched: true });

    // Fire live Google Maps data fetch in parallel (non-blocking)
    get().fetchLiveGoogleData();

    try {
      const cacheKey = [
        oLat.toFixed(5), oLon.toFixed(5), dLat.toFixed(5), dLon.toFixed(5),
        fullPayload.mode_preference, fullPayload.priority,
        fullPayload.max_walking_meters, fullPayload.max_budget_inr,
        fullPayload.has_smart_card, fullPayload.pink_pass,
        fullPayload.wheelchair_accessible, fullPayload.passenger_count,
      ].join("|");
      const cached = routeSearchCache.get(cacheKey);
      if (cached && cached.expiresAt > Date.now()) {
        if (requestId !== routeSearchRequestId) return;
        set({
          searchResult: cached.result,
          isLoading: false,
          selectedRoute: cached.result.routes.length > 0 ? cached.result.routes[0] : null,
          liveData: { ...get().liveData, backendOnline: true },
          error: null,
        });
        return;
      }
      routeSearchAbortController?.abort();
      routeSearchAbortController = new AbortController();
      const resultPromise =
        routeSearchInFlight?.key === cacheKey
          ? routeSearchInFlight.promise
          : searchRoutes(fullPayload, routeSearchAbortController.signal);
      routeSearchInFlight = { key: cacheKey, promise: resultPromise };
      const result = await resultPromise;
      routeSearchCache.set(cacheKey, { expiresAt: Date.now() + 30_000, result });
      while (routeSearchCache.size > 64) {
        routeSearchCache.delete(routeSearchCache.keys().next().value as string);
      }
      if (routeSearchInFlight?.key === cacheKey) routeSearchInFlight = null;
      if (requestId !== routeSearchRequestId) return;
      set({
        searchResult: result,
        isLoading: false,
        selectedRoute: result.routes.length > 0 ? result.routes[0] : null,
        liveData: { ...get().liveData, backendOnline: true },
        error: null,
      });
    } catch {
      if (requestId !== routeSearchRequestId) return;
      // 2️⃣  Graceful fallback to sample transit network
      const fallbackResult = generateSampleRoutes(fullPayload);
      set({
        searchResult: fallbackResult,
        isLoading: false,
        selectedRoute:
          fallbackResult.routes.length > 0 ? fallbackResult.routes[0] : null,
        liveData: { ...get().liveData, backendOnline: false },
        error: "Offline demo — illustrative estimates. Demo fares are not live provider quotes.",
      });
    }
  },

  checkBackendStatus: async (signal?: AbortSignal) => {
    const online = await checkBackendHealth(signal);
    if (signal?.aborted) return false;
    set((state) => ({
      liveData: { ...state.liveData, backendOnline: online },
    }));
    return online;
  },
}));
