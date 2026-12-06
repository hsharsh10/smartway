import axios from "axios";
import {
  SearchRequest,
  SearchResponse,
  PopularCorridor,
  MLModelMetrics,
  LiveBusVehicle,
  BusRouteSummary,
  BusRouteDetail,
  MetroLineSummary,
  MetroLineDetail,
  MetroNetworkMap,
} from "../types";

const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || "/api/v1",
  timeout: 30000,
  headers: {
    "Content-Type": "application/json",
  },
});

export const searchRoutes = async (req: SearchRequest, signal?: AbortSignal): Promise<SearchResponse> => {
  const response = await api.post<SearchResponse>("/routes/search", req, { signal });
  return response.data;
};

export const getPopularCorridors = async (): Promise<PopularCorridor[]> => {
  const response = await api.get<PopularCorridor[]>("/routes/popular-corridors");
  return response.data;
};

export const getMLMetrics = async (): Promise<Record<string, MLModelMetrics>> => {
  const response = await api.get<Record<string, MLModelMetrics>>("/fares/models/metrics");
  return response.data;
};

export const getUserPreferences = async () => {
  const response = await api.get("/preferences");
  return response.data;
};

export const updateUserPreferences = async (prefs: any) => {
  const response = await api.post("/preferences", prefs);
  return response.data;
};

export const getLiveBuses = async (
  lat: number = 28.6328,
  lon: number = 77.2197,
  radiusKm: number = 4.0,
  limit: number = 25
): Promise<LiveBusVehicle[]> => {
  const response = await api.get<LiveBusVehicle[]>("/transit/live-buses", {
    params: { lat, lon, radius_km: radiusKm, limit },
  });
  return response.data;
};

export const getBusRoutes = async (
  query?: string,
  signal?: AbortSignal
): Promise<BusRouteSummary[]> => {
  const response = await api.get<BusRouteSummary[]>("/transit/bus-routes", {
    params: query ? { q: query } : undefined,
    signal,
  });
  return response.data;
};

export const getBusRouteDetail = async (
  routeNumber: string,
  signal?: AbortSignal
): Promise<BusRouteDetail> => {
  const response = await api.get<BusRouteDetail>(
    `/transit/bus-routes/${encodeURIComponent(routeNumber)}`,
    { signal }
  );
  return response.data;
};

export const getMetroRoutes = async (
  query?: string,
  signal?: AbortSignal
): Promise<MetroLineSummary[]> => {
  const response = await api.get<MetroLineSummary[]>("/transit/metro-routes", {
    params: query ? { q: query } : undefined,
    signal,
  });
  return response.data;
};

export const getMetroRouteDetail = async (
  lineId: string,
  signal?: AbortSignal
): Promise<MetroLineDetail> => {
  const response = await api.get<MetroLineDetail>(
    `/transit/metro-routes/${encodeURIComponent(lineId)}`,
    { signal }
  );
  return response.data;
};

export const getMetroNetworkMap = async (signal?: AbortSignal): Promise<MetroNetworkMap> => {
  const response = await api.get<MetroNetworkMap>("/transit/metro-routes/network", {
    signal,
  });
  return response.data;
};

export const checkBackendHealth = async (signal?: AbortSignal): Promise<boolean> => {
  try {
    const response = await api.get<{ status?: string }>("/health", {
      timeout: 5000,
      signal,
    });
    return response.status >= 200 && response.status < 300;
  } catch {
    return false;
  }
};
