import type { FareEstimate } from "../types";

export type FareLabel =
  | "Verified provider quote"
  | "Official tariff estimate"
  | "ML estimate"
  | "Observed fare"
  | "Estimated fare";

const hasVerifiedMetadata = (estimate?: FareEstimate | null): boolean => {
  if (estimate?.classification === "VERIFIED_PROVIDER_QUOTE" &&
      estimate.verification_status === "VERIFIED") return true;
  const details = estimate?.details;
  return details?.classification === "VERIFIED_PROVIDER_QUOTE" &&
    details?.verification_status === "VERIFIED";
};

export const geometryLabel = (source?: string): string | null => {
  if (source === "SYNTHETIC_CORRIDOR") return "Geometry is estimated from a synthetic corridor";
  if (source === "TRANSIT_STATION_COORDINATES") return "Metro path uses station coordinates; rail geometry is unverified";
  if (source === "OLA_MAPS" || source === "GOOGLE_ROUTES" || source === "OSRM") return "Route geometry supplied by external routing";
  return null;
};

export const fareLabel = (estimate?: FareEstimate | null): FareLabel => {
  if (!estimate) return "Estimated fare";
  if (estimate.is_official_tariff === true) return "Official tariff estimate";
  if (estimate.source === "ML_PREDICTED") return "ML estimate";
  if (estimate.source === "OBSERVED") {
    return hasVerifiedMetadata(estimate) ? "Verified provider quote" : "Observed fare";
  }
  return "Estimated fare";
};

export const hasFareBand = (estimate?: FareEstimate | null): boolean => {
  return Number.isFinite(estimate?.range_min) && Number.isFinite(estimate?.range_max);
};

export const confidenceLabel = (estimate?: FareEstimate | null): string => {
  return estimate?.confidence || "Confidence unavailable";
};

export const isEstimatedFare = (estimate?: FareEstimate | null): boolean => {
  if (!estimate) return true;
  if (estimate.source === "LIVE_API") return false;
  return !(estimate.source === "OBSERVED" && hasVerifiedMetadata(estimate));
};
