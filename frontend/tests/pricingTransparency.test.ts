import assert from "node:assert/strict";
import test from "node:test";
import { confidenceLabel, fareLabel, geometryLabel, hasFareBand, isEstimatedFare } from "../src/utils/pricingTransparency.ts";

const base = {
  fare_inr: 100,
  range_min: 90,
  range_max: 115,
  confidence: "Medium" as const,
  source: "ESTIMATED_FALLBACK" as const,
};

test("uses conservative provenance labels", () => {
  assert.equal(fareLabel({ ...base, source: "ESTIMATED_FALLBACK" }), "Estimated fare");
  assert.equal(fareLabel({ ...base, source: "OBSERVED" }), "Observed fare");
  assert.equal(fareLabel({ ...base, source: "ML_PREDICTED" }), "ML estimate");
  assert.equal(fareLabel({ ...base, is_official_tariff: true }), "Official tariff estimate");
  assert.equal(
    fareLabel({ ...base, source: "OBSERVED", details: {
      classification: "VERIFIED_PROVIDER_QUOTE", verification_status: "VERIFIED",
    } }),
    "Verified provider quote",
  );
});

test("handles missing metadata conservatively", () => {
  assert.equal(confidenceLabel(undefined), "Confidence unavailable");
  assert.equal(hasFareBand({ ...base, range_min: undefined }), false);
  assert.equal(isEstimatedFare({ ...base, source: "OBSERVED" }), true);
  assert.equal(isEstimatedFare({ ...base, source: "LIVE_API" }), false);
});

test("uses explicit public provenance and geometry metadata only", () => {
  assert.equal(fareLabel({ ...base, source: "OBSERVED", classification: "VERIFIED_PROVIDER_QUOTE", verification_status: "VERIFIED" }), "Verified provider quote");
  assert.equal(fareLabel({ ...base, source: "OBSERVED", classification: "MANUAL_PROVIDER_QUOTE", verification_status: "VERIFIED" }), "Observed fare");
  assert.equal(geometryLabel("SYNTHETIC_CORRIDOR"), "Geometry is estimated from a synthetic corridor");
  assert.equal(geometryLabel(undefined), null);
});
