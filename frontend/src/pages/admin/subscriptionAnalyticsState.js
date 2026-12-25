export function getDefaultAnalyticsDateRange(now = new Date()) {
  const toDateInput = (date) => {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const day = String(date.getDate()).padStart(2, "0");
    return `${year}-${month}-${day}`;
  };
  const start = new Date(now.getFullYear(), now.getMonth() - 11, 1);
  return {
    startDate: toDateInput(start),
    endDate: toDateInput(now),
  };
}

export function buildAnalyticsFilters(filters) {
  return {
    start_date: filters.startDate,
    end_date: filters.endDate,
    granularity: filters.granularity,
    ...(filters.status ? { status: filters.status } : {}),
    ...(filters.plan ? { plan: filters.plan } : {}),
  };
}

export function validateAnalyticsResponse(data) {
  const summary = data?.summary;
  const isCount = (value) => Number.isSafeInteger(value) && value >= 0;
  if (
    !summary ||
    !isCount(summary.total_subscriptions) ||
    !isCount(summary.active_subscriptions) ||
    !isCount(summary.expired_subscriptions) ||
    !Array.isArray(summary.total_revenue) ||
    !summary.total_revenue.every(
      (row) =>
        typeof row?.currency === "string" &&
        Number.isFinite(Number(row.amount)),
    ) ||
    !Array.isArray(data.subscription_growth) ||
    !Array.isArray(data.status_distribution) ||
    !Array.isArray(data.revenue_trend) ||
    !Array.isArray(data.plan_distribution) ||
    !Array.isArray(data.filter_options?.statuses) ||
    !Array.isArray(data.filter_options?.plans)
  ) {
    throw new Error("The subscription analytics response was invalid.");
  }
  return data;
}

export function normalizeLineChartData(data) {
  if (!Array.isArray(data)) {
    return [];
  }
  return data
    .filter(
      (point) =>
        point !== null &&
        typeof point === "object" &&
        typeof point.period === "string" &&
        point.period.trim() !== "" &&
        point.value !== null &&
        point.value !== undefined &&
        Number.isFinite(Number(point.value)),
    )
    .map((point) => ({
      period: point.period,
      value: Number(point.value),
    }));
}

export function getLineChartLabelIndexes(data) {
  if (!Array.isArray(data) || data.length === 0) {
    return [];
  }
  const labelCount = Math.min(5, data.length);
  return [
    ...new Set(
      Array.from({ length: labelCount }, (_item, index) =>
        Math.round(
          (index * (data.length - 1)) / (labelCount - 1 || 1),
        ),
      ),
    ),
  ];
}

export function getAnalyticsViewState({
  isCurrentResponse,
  loading,
  errorMessage,
}) {
  if (isCurrentResponse) {
    return loading ? "refreshing" : "ready";
  }
  if (loading) {
    return "loading";
  }
  if (errorMessage) {
    return "error";
  }
  return "loading";
}

export function getAnalyticsErrorMessage(error) {
  const responseData = error?.response?.data;
  if (typeof responseData?.detail === "string") {
    return responseData.detail;
  }
  const validationMessage = Object.values(responseData || {})
    .flat()
    .find((message) => typeof message === "string");
  return validationMessage || error?.message ||
    "Subscription analytics could not be loaded.";
}

export function buildPeriodSeries(
  startDate,
  endDate,
  granularity,
  points,
  valueKey,
) {
  const parseDate = (value) => {
    if (typeof value !== "string") {
      return null;
    }
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    if (!match) {
      return null;
    }
    const [, yearValue, monthValue, dayValue] = match;
    const date = new Date(
      Number(yearValue),
      Number(monthValue) - 1,
      Number(dayValue),
    );
    if (
      date.getFullYear() !== Number(yearValue) ||
      date.getMonth() !== Number(monthValue) - 1 ||
      date.getDate() !== Number(dayValue)
    ) {
      return null;
    }
    return date;
  };
  if (!Array.isArray(points)) {
    return [];
  }
  const start = parseDate(startDate);
  const end = parseDate(endDate);
  if (!start || !end || start > end) {
    return [];
  }
  const values = new Map(
    points
      .filter(
        (point) =>
          point !== null &&
          typeof point === "object" &&
          typeof point.period === "string" &&
          point.period.trim() !== "" &&
          point[valueKey] !== null &&
          point[valueKey] !== undefined &&
          Number.isFinite(Number(point[valueKey])),
      )
      .map((point) => [point.period, Number(point[valueKey])]),
  );
  const series = [];
  const cursor = new Date(
    start.getFullYear(),
    granularity === "YEARLY" ? 0 : start.getMonth(),
    1,
  );
  const lastYear = end.getFullYear();
  const lastMonth = granularity === "YEARLY" ? 0 : end.getMonth();

  while (
    cursor.getFullYear() < lastYear ||
    (cursor.getFullYear() === lastYear && cursor.getMonth() <= lastMonth)
  ) {
    const period = granularity === "YEARLY"
      ? String(cursor.getFullYear())
      : `${cursor.getFullYear()}-${String(cursor.getMonth() + 1).padStart(2, "0")}`;
    series.push({ period, value: values.get(period) || 0 });
    if (granularity === "YEARLY") {
      cursor.setFullYear(cursor.getFullYear() + 1);
    } else {
      cursor.setMonth(cursor.getMonth() + 1);
    }
  }
  return series;
}
