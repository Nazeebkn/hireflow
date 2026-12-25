import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildAnalyticsFilters,
  buildPeriodSeries,
  getLineChartLabelIndexes,
  getAnalyticsErrorMessage,
  getDefaultAnalyticsDateRange,
  getAnalyticsViewState,
  normalizeLineChartData,
  validateAnalyticsResponse,
} from "./subscriptionAnalyticsState.js";

describe("admin subscription analytics state", () => {
  it("uses a rolling twelve-month date range and serializes active filters", () => {
    assert.deepEqual(
      getDefaultAnalyticsDateRange(new Date(2026, 0, 7)),
      { startDate: "2025-02-01", endDate: "2026-01-07" },
    );
    assert.deepEqual(
      buildAnalyticsFilters({
        startDate: "2025-02-01",
        endDate: "2026-01-07",
        granularity: "MONTHLY",
        status: "",
        plan: "GROWTH",
      }),
      {
        start_date: "2025-02-01",
        end_date: "2026-01-07",
        granularity: "MONTHLY",
        plan: "GROWTH",
      },
    );
  });

  it("fills chart periods with zeroes without mixing currencies or gaps", () => {
    assert.deepEqual(
      buildPeriodSeries(
        "2026-01-15",
        "2026-03-02",
        "MONTHLY",
        [
          { period: "2026-01", amount: "20.00" },
          { period: "2026-03", amount: "50.00" },
        ],
        "amount",
      ),
      [
        { period: "2026-01", value: 20 },
        { period: "2026-02", value: 0 },
        { period: "2026-03", value: 50 },
      ],
    );
  });

  it("normalizes valid line data and safely handles missing or malformed datasets", () => {
    const data = [
      { period: "2026-01", value: 10 },
      { period: "2026-02", value: "20.5" },
      null,
      { period: "", value: 30 },
      { period: "2026-03", value: null },
    ];
    assert.deepEqual(normalizeLineChartData(data), [
      { period: "2026-01", value: 10 },
      { period: "2026-02", value: 20.5 },
    ]);
    assert.deepEqual(normalizeLineChartData(undefined), []);
    assert.deepEqual(normalizeLineChartData(null), []);
    assert.deepEqual(normalizeLineChartData([]), []);
    assert.deepEqual(normalizeLineChartData({}), []);
  });

  it("creates chart labels from valid arrays and handles empty data", () => {
    const series = Array.from({ length: 7 }, (_item, index) => ({
      period: `2026-0${index + 1}`,
      value: index,
    }));
    assert.deepEqual(getLineChartLabelIndexes(series), [0, 2, 3, 5, 6]);
    assert.deepEqual(getLineChartLabelIndexes(undefined), []);
    assert.deepEqual(getLineChartLabelIndexes(null), []);
    assert.deepEqual(getLineChartLabelIndexes([]), []);
  });

  it("validates analytics response data and exposes API errors", () => {
    const response = {
      summary: {
        total_subscriptions: 0,
        active_subscriptions: 0,
        expired_subscriptions: 0,
        total_revenue: [],
      },
      subscription_growth: [],
      status_distribution: [],
      revenue_trend: [],
      plan_distribution: [],
      filter_options: { statuses: [], plans: [] },
    };
    assert.equal(validateAnalyticsResponse(response), response);
    assert.throws(() => validateAnalyticsResponse({}), /response was invalid/);
    assert.throws(
      () =>
        validateAnalyticsResponse({
          ...response,
          subscription_growth: undefined,
        }),
      /response was invalid/,
    );
    assert.throws(
      () =>
        validateAnalyticsResponse({
          ...response,
          revenue_trend: null,
        }),
      /response was invalid/,
    );
    assert.equal(
      getAnalyticsErrorMessage({
        response: { data: { start_date: ["Start date is invalid."] } },
      }),
      "Start date is invalid.",
    );
  });

  it("distinguishes loading, ready, refreshing, and error states", () => {
    assert.equal(
      getAnalyticsViewState({
        isCurrentResponse: false,
        loading: true,
        errorMessage: "",
      }),
      "loading",
    );
    assert.equal(
      getAnalyticsViewState({
        isCurrentResponse: true,
        loading: true,
        errorMessage: "",
      }),
      "refreshing",
    );
    assert.equal(
      getAnalyticsViewState({
        isCurrentResponse: true,
        loading: false,
        errorMessage: "",
      }),
      "ready",
    );
    assert.equal(
      getAnalyticsViewState({
        isCurrentResponse: false,
        loading: false,
        errorMessage: "Request failed",
      }),
      "error",
    );
  });
});
