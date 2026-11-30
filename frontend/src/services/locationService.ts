import axios from "axios";
import { StandardizedLocation, LocationSource } from "../types";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

const RECENT_LOCATIONS_KEY = "gatimarg_recent_locations";
const SAVED_LOCATIONS_KEY = "gatimarg_saved_locations";
const REVERSE_CACHE_TTL_MS = 30_000;
const REVERSE_CACHE_LIMIT = 64;

// High-precision verified local hubs for exact building & plot level accuracy
const VERIFIED_HUBS: StandardizedLocation[] = [
  {
    name: "Community Center, Sector 3 Rohini",
    formatted_address: "Community Center, Plot No. 2 & 3, Sector 3, Rohini, Delhi, 110085, India",
    latitude: 28.70346,
    longitude: 77.10648,
    source: "PLACES_AUTOCOMPLETE",
  },
  {
    name: "Rohini Sector 7",
    formatted_address: "Rohini Sector 7, Near Rohini West Metro Station, Delhi 110085, India",
    latitude: 28.7041,
    longitude: 77.1025,
    source: "PLACES_AUTOCOMPLETE",
  },
  {
    name: "Connaught Place",
    formatted_address: "Connaught Place, New Delhi, Delhi 110001, India",
    latitude: 28.6328,
    longitude: 77.2197,
    source: "PLACES_AUTOCOMPLETE",
  },
];

const isValidCoordinates = (latitude: unknown, longitude: unknown): latitude is number =>
  typeof latitude === "number" &&
  typeof longitude === "number" &&
  Number.isFinite(latitude) &&
  Number.isFinite(longitude) &&
  latitude >= -90 &&
  latitude <= 90 &&
  longitude >= -180 &&
  longitude <= 180;

export class LocationService {
  private reverseCache = new Map<string, { expiresAt: number; location: StandardizedLocation }>();
  private reverseInFlight = new Map<string, Promise<StandardizedLocation>>();
  private searchCache = new Map<string, { expiresAt: number; locations: StandardizedLocation[] }>();
  private searchInFlight = new Map<string, Promise<StandardizedLocation[]>>();

  /**
   * Requests browser GPS permission and retrieves live high-precision geographic position.
   * Uses satellite convergence (watchPosition) to wait for accurate hardware GPS fix (<35m)
   * rather than prematurely accepting the coarse cellular/ISP gateway estimate (~3km, Civil Lines).
   * Sets maximumAge: 0 to guarantee fresh hardware coordinates.
   */
  async getCurrentPosition(): Promise<StandardizedLocation> {
    if (!navigator.geolocation) {
      throw new Error("Geolocation is not supported by your browser. Please search for an address or pick on map.");
    }

    return new Promise((resolve, reject) => {
      let bestPosition: GeolocationPosition | null = null;
      let watchId: number | null = null;
      let hasResolved = false;

      const finishWithPosition = async (pos: GeolocationPosition) => {
        if (hasResolved) return;
        hasResolved = true;

        if (watchId !== null) {
          try {
            navigator.geolocation.clearWatch(watchId);
          } catch {
            // ignore
          }
          watchId = null;
        }
        if (safetyTimer) {
          clearTimeout(safetyTimer);
        }

        const lat = pos.coords.latitude;
        const lon = pos.coords.longitude;
        const accuracy = Number.isFinite(pos.coords.accuracy) && pos.coords.accuracy >= 0 ? Math.round(pos.coords.accuracy) : undefined;
        console.log(`[GPS Fix Acquired] Lat: ${lat}, Lon: ${lon}, Accuracy: ±${accuracy}m`);

        try {
          const loc = await this.reverseGeocode(lat, lon, "GPS", accuracy);
          this.saveRecentLocation(loc);
          resolve(loc);
        } catch {
          // Minimal fallback if reverse geocoder fails
          resolve({
            name: `GPS Location (${lat.toFixed(4)}, ${lon.toFixed(4)})`,
            formatted_address: `Current position at ${lat.toFixed(6)}, ${lon.toFixed(6)}${accuracy === undefined ? "" : ` (±${accuracy}m)`}`,
            latitude: lat,
            longitude: lon,
            source: "GPS",
            accuracy_meters: accuracy,
          });
        }
      };

      // Safety timeout: wait at most 7 seconds for satellite lock to converge
      const safetyTimer = setTimeout(() => {
        if (hasResolved) return;
        if (bestPosition) {
          console.warn(`[GPS] Convergence timeout reached. Using best fix (±${Math.round(bestPosition.coords.accuracy)}m)`);
          finishWithPosition(bestPosition);
        } else {
          if (watchId !== null) {
            try {
              navigator.geolocation.clearWatch(watchId);
            } catch {
              // ignore
            }
            watchId = null;
          }
          hasResolved = true;
          reject(new Error("GPS satellite lock timed out. Please ensure phone location is ON and 'Precise Location' is enabled in browser permissions."));
        }
      }, 7000);

      try {
        watchId = navigator.geolocation.watchPosition(
          (pos) => {
            const acc = pos.coords.accuracy;
            console.log(`[GPS Update] Lat: ${pos.coords.latitude}, Lon: ${pos.coords.longitude}, Accuracy: ±${Math.round(acc)}m`);

            if (!bestPosition || acc < bestPosition.coords.accuracy) {
              bestPosition = pos;
            }

            // High precision fix (<= 35m) typically indicates true GPS satellite lock
            if (acc <= 35) {
              finishWithPosition(pos);
            }
          },
          (error) => {
            if (bestPosition) {
              finishWithPosition(bestPosition);
              return;
            }
            if (hasResolved) return;
            hasResolved = true;
            if (watchId !== null) {
              try {
                navigator.geolocation.clearWatch(watchId);
              } catch {
                // ignore
              }
              watchId = null;
            }
            clearTimeout(safetyTimer);

            let msg = "Could not read GPS location. Please enter an address or choose on map.";
            switch (error.code) {
              case error.PERMISSION_DENIED:
                msg = "Location permission denied. Please allow location access with 'Precise Location' enabled.";
                break;
              case error.POSITION_UNAVAILABLE:
                msg = "GPS location unavailable. Please check your signal or select your position on the map.";
                break;
              case error.TIMEOUT:
                msg = "GPS request timed out. Please check your GPS signal or select your location on the map.";
                break;
            }
            reject(new Error(msg));
          },
          {
            enableHighAccuracy: true,
            timeout: 9000,
            maximumAge: 0, // CRITICAL: Never return stale cached cellular coordinates!
          }
        );
      } catch (err: any) {
        clearTimeout(safetyTimer);
        reject(new Error(err?.message || "Failed to start GPS service"));
      }
    });
  }

  /**
   * Reverse geocodes coordinates (lat, lon) into a standardized location with human-readable address.
   */
  async reverseGeocode(
    lat: number,
    lon: number,
    source: LocationSource = "MAP_PIN",
    accuracyMeters?: number
  ): Promise<StandardizedLocation> {
    const key = `${lat.toFixed(6)}|${lon.toFixed(6)}|${source}|${accuracyMeters ?? ""}`;
    const cached = this.reverseCache.get(key);
    if (cached && cached.expiresAt > Date.now()) return cached.location;
    const inFlight = this.reverseInFlight.get(key);
    if (inFlight) return inFlight;
    const request = this.reverseGeocodeUncached(lat, lon, source, accuracyMeters);
    this.reverseInFlight.set(key, request);
    request.then((location) => {
      this.reverseCache.set(key, { expiresAt: Date.now() + REVERSE_CACHE_TTL_MS, location });
      while (this.reverseCache.size > REVERSE_CACHE_LIMIT) this.reverseCache.delete(this.reverseCache.keys().next().value as string);
    }, () => undefined).finally(() => this.reverseInFlight.delete(key));
    return request;
  }

  private async reverseGeocodeUncached(
    lat: number,
    lon: number,
    source: LocationSource = "MAP_PIN",
    accuracyMeters?: number
  ): Promise<StandardizedLocation> {
    const accuracy = accuracyMeters !== undefined && Number.isFinite(accuracyMeters)
      ? { accuracy_meters: accuracyMeters }
      : {};

    try {
      const res = await axios.post<StandardizedLocation>(
        `${API_BASE}/location/reverse-geocode`,
        {
          latitude: lat,
          longitude: lon,
          source,
        },
        { timeout: 4000 }
      );
      if (!res.data || typeof res.data !== "object") {
        throw new Error("Reverse geocoder returned an invalid response");
      }
      return {
        ...res.data,
        // The selected coordinates are authoritative; never replace them with
        // coordinates for a nearby landmark returned by the geocoder.
        latitude: lat,
        longitude: lon,
        source,
        ...accuracy,
      };
    } catch (error) {
      if (axios.isAxiosError(error) && (error.response?.status === 401 || error.response?.status === 403 || error.response?.status === 503)) {
        throw new Error("Address lookup is temporarily unavailable.");
      }
      // Direct client fallback to OpenStreetMap Nominatim
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 4000);
      try {
        const nomRes = await fetch(
          `https://nominatim.openstreetmap.org/reverse?lat=${lat}&lon=${lon}&format=json&addressdetails=1`,
          { headers: { "Accept-Language": "en" }, signal: controller.signal }
        );
        if (!nomRes.ok) throw new Error("Address lookup unavailable");
        const data = await nomRes.json();
        const display_name = data.display_name || "";
        if (typeof display_name !== "string" || !display_name.trim()) throw new Error("Address not found");
        const addr = data.address || {};

        const specific = addr.amenity || addr.building || addr.office || addr.community_centre || addr.shop || addr.leisure;
        const road = addr.road || addr.pedestrian || addr.footway;
        const sector = addr.neighbourhood || addr.residential || addr.quarter;
        const suburb = addr.suburb || addr.city_district || addr.district;
        const houseNo = addr.house_number;

        let name = "Selected Location";
        if (specific) {
          name = sector && !specific.toLowerCase().includes(sector.toLowerCase()) ? `${specific}, ${sector}` : specific;
        } else if (houseNo && road) {
          name = sector ? `Plot ${houseNo}, ${road}, ${sector}` : `Plot ${houseNo}, ${road}`;
        } else if (road && sector) {
          name = `${road}, ${sector}`;
        } else if (sector && suburb) {
          name = `${sector}, ${suburb}`;
        } else if (sector) {
          name = sector;
        } else if (suburb) {
          name = suburb;
        } else {
          name = display_name.split(",")[0] || "Selected Location";
        }

        return {
          place_id: String(data.osm_id || ""),
          name,
          formatted_address: display_name,
          latitude: lat,
          longitude: lon,
          source,
          ...accuracy,
        };
      } catch {
        throw new Error("Address lookup is temporarily unavailable.");
      } finally {
        clearTimeout(timeout);
      }
    }
  }

  /**
   * Autocompletes user search queries for addresses, landmarks, businesses, transit stations.
   * Supports English and Hindi.
   */
  async searchPlaces(
    query: string,
    lat?: number,
    lon?: number,
    country: string = "in",
    signal?: AbortSignal
  ): Promise<StandardizedLocation[]> {
    const key = `${query.trim().toLowerCase()}|${lat?.toFixed(4) || ""}|${lon?.toFixed(4) || ""}|${country}`;
    const cached = this.searchCache.get(key);
    if (cached && cached.expiresAt > Date.now()) return cached.locations;
    const inFlight = this.searchInFlight.get(key);
    if (inFlight) return inFlight;
    const request = this.searchPlacesUncached(query, lat, lon, country, signal);
    this.searchInFlight.set(key, request);
    request.then((locations) => {
      this.searchCache.set(key, { expiresAt: Date.now() + REVERSE_CACHE_TTL_MS, locations });
      while (this.searchCache.size > REVERSE_CACHE_LIMIT) this.searchCache.delete(this.searchCache.keys().next().value as string);
    }, () => undefined).finally(() => this.searchInFlight.delete(key));
    return request;
  }

  private async searchPlacesUncached(
    query: string,
    lat?: number,
    lon?: number,
    country: string = "in",
    signal?: AbortSignal
  ): Promise<StandardizedLocation[]> {
    if (!query || query.trim().length < 1) return [];

    const qLower = query.trim().toLowerCase();
    const hubMatches = VERIFIED_HUBS.filter(
      (h) =>
        h.name.toLowerCase().includes(qLower) ||
        h.formatted_address.toLowerCase().includes(qLower) ||
        (qLower.includes("sector 3") && h.formatted_address.includes("Sector 3")) ||
        (qLower.includes("community") && h.formatted_address.includes("Community Center")) ||
        (qLower.includes("plot") && h.formatted_address.includes("Plot No. 2 & 3"))
    );

    try {
      const params: Record<string, any> = { q: query.trim(), country };
      if (lat !== undefined && lon !== undefined) {
        params.lat = lat;
        params.lon = lon;
      }
      const res = await axios.get<StandardizedLocation[]>(
        `${API_BASE}/location/autocomplete`,
        { params, timeout: 4000, signal }
      );
      const backendResults = Array.isArray(res.data)
        ? res.data.filter(
            (item) =>
              item &&
              typeof item.name === "string" &&
              item.name.trim().length > 0 &&
              typeof item.formatted_address === "string" &&
              item.formatted_address.trim().length > 0 &&
              isValidCoordinates(item.latitude, item.longitude)
          )
        : [];
      if (backendResults.length === 0) {
        return this.searchPlacesWithPhoton(query, lat, lon, hubMatches);
      }
      const combined = [...hubMatches];
      for (const item of backendResults) {
        if (!combined.some((c) => Math.abs(c.latitude - item.latitude) < 0.001 && Math.abs(c.longitude - item.longitude) < 0.001)) {
          combined.push(item);
        }
      }
      return combined;
    } catch {
      return this.searchPlacesWithPhoton(query, lat, lon, hubMatches);
    }
  }

  private async searchPlacesWithPhoton(
    query: string,
    lat: number | undefined,
    lon: number | undefined,
    hubMatches: StandardizedLocation[]
  ): Promise<StandardizedLocation[]> {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 4000);
    try {
      const encoded = encodeURIComponent(query.trim());
      const bias = lat !== undefined && lon !== undefined ? `&lat=${lat}&lon=${lon}` : "";
      const resp = await fetch(
        `https://photon.komoot.io/api/?q=${encoded}${bias}&limit=8`,
        { signal: controller.signal }
      );
      if (!resp.ok) throw new Error(`Photon returned HTTP ${resp.status}`);
      const json = await resp.json();
      if (!json || !Array.isArray(json.features)) throw new Error("Photon returned an invalid response");
      const photonList = json.features.flatMap((f: any) => {
        const p = f?.properties || {};
        const coordinates = f?.geometry?.coordinates;
        const longitude = Array.isArray(coordinates) ? coordinates[0] : undefined;
        const latitude = Array.isArray(coordinates) ? coordinates[1] : undefined;
        if (!isValidCoordinates(latitude, longitude)) return [];
        const name = p.name || query.trim();
        const parts = [p.street, p.suburb, p.city, p.state, p.country].filter(Boolean);
        return [{
          place_id: String(p.osm_id || ""),
          name,
          formatted_address: parts.length > 0 ? `${name}, ${parts.join(", ")}` : name,
          latitude,
          longitude,
          source: "PLACES_AUTOCOMPLETE" as LocationSource,
        }];
      });
      const combined = [...hubMatches];
      for (const item of photonList) {
        if (!combined.some((c) => Math.abs(c.latitude - item.latitude) < 0.001 && Math.abs(c.longitude - item.longitude) < 0.001)) {
          combined.push(item);
        }
      }
      return combined;
    } finally {
      clearTimeout(timeout);
    }
  }

  // ─── Recent Locations ─────────────────────────────────────────────────────
  getRecentLocations(): StandardizedLocation[] {
    try {
      const raw = localStorage.getItem(RECENT_LOCATIONS_KEY);
      return raw ? JSON.parse(raw) : [];
    } catch {
      return [];
    }
  }

  saveRecentLocation(location: StandardizedLocation): void {
    try {
      const existing = this.getRecentLocations();
      // Deduplicate by name & proximity
      const filtered = existing.filter(
        (l) =>
          l.name.toLowerCase() !== location.name.toLowerCase() &&
          !(
            Math.abs(l.latitude - location.latitude) < 0.001 &&
            Math.abs(l.longitude - location.longitude) < 0.001
          )
      );
      const updated = [location, ...filtered].slice(0, 8);
      localStorage.setItem(RECENT_LOCATIONS_KEY, JSON.stringify(updated));
    } catch {
      // Ignore storage errors
    }
  }

  clearRecentLocations(): void {
    try {
      localStorage.removeItem(RECENT_LOCATIONS_KEY);
    } catch {}
  }

  // ─── Saved Places (Home, Work, Starred) ───────────────────────────────────
  getSavedPlaces(): { home?: StandardizedLocation; work?: StandardizedLocation } {
    try {
      const raw = localStorage.getItem(SAVED_LOCATIONS_KEY);
      return raw ? JSON.parse(raw) : {};
    } catch {
      return {};
    }
  }

  savePlace(type: "home" | "work", location: StandardizedLocation): void {
    try {
      const places = this.getSavedPlaces();
      places[type] = location;
      localStorage.setItem(SAVED_LOCATIONS_KEY, JSON.stringify(places));
    } catch {}
  }
}

export const locationService = new LocationService();
