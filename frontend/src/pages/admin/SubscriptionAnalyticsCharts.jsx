import {
  buildPeriodSeries,
  getLineChartLabelIndexes,
  normalizeLineChartData,
} from "./subscriptionAnalyticsState";

const chartColors = {
  ACTIVE: "#059669",
  EXPIRED: "#64748b",
  PENDING: "#d97706",
  CANCELLED: "#dc2626",
  STARTER: "#0284c7",
  GROWTH: "#7c3aed",
  BUSINESS: "#0f766e",
  fallback: "#2563eb",
};

function formatLabel(value) {
  return String(value || "")
    .toLowerCase()
    .replace(/_/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function formatPeriod(value) {
  if (/^\d{4}$/.test(value)) {
    return value;
  }
  const [year, month] = value.split("-").map(Number);
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    year: "2-digit",
  }).format(new Date(year, month - 1, 1));
}

function formatAmount(value, currency) {
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
      maximumFractionDigits: 2,
    }).format(Number(value));
  } catch {
    return `${currency} ${value}`;
  }
}

function ChartCard({ title, description, children, className = "" }) {
  return (
    <section
      className={`min-w-0 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6 ${className}`}
    >
      <div className="mb-5">
        <h2 className="text-base font-semibold text-slate-900">{title}</h2>
        <p className="mt-1 text-sm leading-5 text-slate-500">{description}</p>
      </div>
      {children}
    </section>
  );
}

function EmptyChart({ children }) {
  return (
    <div className="flex min-h-56 items-center justify-center rounded-xl bg-slate-50 px-5 text-center text-sm text-slate-500">
      {children}
    </div>
  );
}

function LineChart({
  data,
  color,
  formatValue,
  formatAxisValue = formatValue,
  label,
}) {
  const chartData = normalizeLineChartData(data);
  if (chartData.length === 0) {
    return <EmptyChart>No data is available for this date range.</EmptyChart>;
  }

  const width = 720;
  const height = 272;
  const padding = { top: 16, right: 18, bottom: 46, left: 64 };
  const plotWidth = width - padding.left - padding.right;
  const plotHeight = height - padding.top - padding.bottom;
  const maxValue = Math.max(1, ...chartData.map((point) => point.value));
  const x = (index) => (
    padding.left +
    (
      chartData.length === 1
        ? plotWidth / 2
        : (index / (chartData.length - 1)) * plotWidth
    )
  );
  const y = (value) => (
    padding.top + plotHeight - (value / maxValue) * plotHeight
  );
  const points = chartData.map(
    (point, index) => `${x(index)},${y(point.value)}`,
  );
  const labelIndexes = getLineChartLabelIndexes(chartData);
  const gridValues = [0, 0.25, 0.5, 0.75, 1].map(
    (ratio) => Math.round(maxValue * ratio),
  );

  return (
    <div className="w-full overflow-x-auto">
      <svg
        role="img"
        aria-label={label}
        viewBox={`0 0 ${width} ${height}`}
        className="min-w-[34rem] w-full"
      >
        <title>{label}</title>
        {gridValues.map((value, index) => {
          const lineY = padding.top + plotHeight * (index / 4);
          return (
            <g key={`${value}-${index}`}>
              <line
                x1={padding.left}
                x2={width - padding.right}
                y1={lineY}
                y2={lineY}
                stroke="#e2e8f0"
                strokeDasharray={index === 4 ? "0" : "4 5"}
              />
              <text
                x={padding.left - 10}
                y={lineY + 4}
                textAnchor="end"
                className="fill-slate-500"
                fontSize="11"
              >
                {formatAxisValue(value)}
              </text>
            </g>
          );
        })}
        <polyline
          fill="none"
          points={points.join(" ")}
          stroke={color}
          strokeWidth="3"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        {chartData.map((point, index) => (
          <circle
            key={point.period}
            cx={x(index)}
            cy={y(point.value)}
            r="4.5"
            fill="white"
            stroke={color}
            strokeWidth="2.5"
          >
            <title>
              {`${point.period}: ${formatValue(point.value)}`}
            </title>
          </circle>
        ))}
        {labelIndexes.map((index) => (
          <text
            key={chartData[index].period}
            x={x(index)}
            y={height - 15}
            textAnchor="middle"
            className="fill-slate-500"
            fontSize="11"
          >
            {formatPeriod(chartData[index].period)}
          </text>
        ))}
      </svg>
    </div>
  );
}

function StatusDistribution({ points }) {
  const width = 220;
  const center = width / 2;
  const radius = 72;
  const circumference = 2 * Math.PI * radius;
  const chartPoints = Array.isArray(points)
    ? points.filter(
        (point) =>
          point !== null &&
          typeof point === "object" &&
          typeof point.status === "string" &&
          Number.isFinite(Number(point.count)),
      )
    : [];
  if (chartPoints.length === 0) {
    return <EmptyChart>No subscription status data is available.</EmptyChart>;
  }
  const total = chartPoints.reduce(
    (sum, point) => sum + Number(point.count),
    0,
  );

  return (
    <div className="grid items-center gap-5 sm:grid-cols-[220px_1fr]">
      <svg
        role="img"
        aria-label="Subscription status distribution"
        viewBox={`0 0 ${width} ${width}`}
        className="mx-auto w-full max-w-[220px]"
      >
        <title>Subscription status distribution</title>
        <circle
          cx={center}
          cy={center}
          r={radius}
          fill="none"
          stroke="#e2e8f0"
          strokeWidth="22"
        />
        {chartPoints.map((point, index) => {
          const segment = total
            ? (point.count / total) * circumference
            : 0;
          const segmentOffset = points
            .slice(0, index)
            .reduce(
              (sum, precedingPoint) =>
                sum + (precedingPoint.count / (total || 1)) * circumference,
              0,
            );
          return segment ? (
            <circle
              key={point.status}
              cx={center}
              cy={center}
              r={radius}
              fill="none"
              stroke={chartColors[point.status] || chartColors.fallback}
              strokeWidth="22"
              strokeDasharray={`${segment} ${circumference - segment}`}
              strokeDashoffset={-segmentOffset}
              transform={`rotate(-90 ${center} ${center})`}
            />
          ) : null;
        })}
        <text
          x={center}
          y={center - 2}
          textAnchor="middle"
          className="fill-slate-900"
          fontSize="28"
          fontWeight="700"
        >
          {total.toLocaleString()}
        </text>
        <text
          x={center}
          y={center + 20}
          textAnchor="middle"
          className="fill-slate-500"
          fontSize="11"
        >
          subscriptions
        </text>
      </svg>
      <ul className="space-y-3">
        {chartPoints.map((point) => (
          <li
            key={point.status}
            className="flex items-center justify-between gap-3 text-sm"
          >
            <span className="flex min-w-0 items-center gap-2 text-slate-600">
              <span
                aria-hidden="true"
                className="h-2.5 w-2.5 shrink-0 rounded-full"
                style={{
                  backgroundColor:
                    chartColors[point.status] || chartColors.fallback,
                }}
              />
              <span className="truncate">{formatLabel(point.status)}</span>
            </span>
            <span className="shrink-0 font-medium text-slate-900">
              {point.count.toLocaleString()}{" "}
              <span className="font-normal text-slate-500">
                ({Number(point.percentage).toFixed(2)}%)
              </span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function PlanDistribution({ points }) {
  const chartPoints = Array.isArray(points)
    ? points.filter(
        (point) =>
          point !== null &&
          typeof point === "object" &&
          typeof point.plan === "string" &&
          Number.isFinite(Number(point.count)),
      )
    : [];
  if (chartPoints.length === 0) {
    return <EmptyChart>No subscriptions are available for this range.</EmptyChart>;
  }

  const maximum = Math.max(
    1,
    ...chartPoints.map((point) => Number(point.count)),
  );
  return (
    <div className="space-y-5">
      {chartPoints.map((point) => (
        <div key={point.plan}>
          <div className="mb-2 flex items-center justify-between gap-3 text-sm">
            <span className="font-medium text-slate-700">
              {formatLabel(point.plan)}
            </span>
            <span className="text-slate-500">
              {point.count.toLocaleString()} ·{" "}
              {Number(point.percentage).toFixed(2)}%
            </span>
          </div>
          <div className="h-2.5 overflow-hidden rounded-full bg-slate-100">
            <div
              className="h-full rounded-full"
              style={{
                width: `${(point.count / maximum) * 100}%`,
                backgroundColor:
                  chartColors[point.plan] || chartColors.fallback,
              }}
            />
          </div>
        </div>
      ))}
    </div>
  );
}

export default function SubscriptionAnalyticsCharts({
  analytics,
  startDate,
  endDate,
  granularity,
}) {
  const analyticsData =
    analytics !== null && typeof analytics === "object" ? analytics : {};
  const summary =
    analyticsData.summary !== null &&
    typeof analyticsData.summary === "object"
      ? analyticsData.summary
      : {};
  const totalSubscriptions = Number.isSafeInteger(
    summary.total_subscriptions,
  )
    ? summary.total_subscriptions
    : 0;
  const subscriptionGrowth = Array.isArray(
    analyticsData.subscription_growth,
  )
    ? analyticsData.subscription_growth
    : [];
  const statusDistribution = Array.isArray(
    analyticsData.status_distribution,
  )
    ? analyticsData.status_distribution
    : [];
  const revenueTrend = Array.isArray(analyticsData.revenue_trend)
    ? analyticsData.revenue_trend
    : [];
  const planDistribution = Array.isArray(analyticsData.plan_distribution)
    ? analyticsData.plan_distribution
    : [];
  const growthSeries = buildPeriodSeries(
    startDate,
    endDate,
    granularity,
    subscriptionGrowth,
    "count",
  );
  const currencies = [
    ...new Set(
      revenueTrend
        .filter(
          (point) =>
            point !== null &&
            typeof point === "object" &&
            typeof point.currency === "string" &&
            point.currency.trim() !== "",
        )
        .map((point) => point.currency),
    ),
  ];

  return (
    <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
      <ChartCard
        title="Subscription Growth Trend"
        description="New subscriptions by creation date for the selected range."
      >
        {totalSubscriptions > 0 ? (
          <LineChart
            data={growthSeries}
            color="#1d4ed8"
            formatValue={(value) => value.toLocaleString()}
            label="New subscriptions by period"
          />
        ) : (
          <EmptyChart>No new subscriptions in this date range.</EmptyChart>
        )}
      </ChartCard>

      <ChartCard
        title="Subscription Status Distribution"
        description="Current subscription status counts for the selected dataset."
      >
        {totalSubscriptions > 0 ? (
          <StatusDistribution points={statusDistribution} />
        ) : (
          <EmptyChart>No subscriptions are available for this range.</EmptyChart>
        )}
      </ChartCard>

      {currencies.length ? currencies.map((currency) => {
        const currencyPoints = revenueTrend.filter(
          (point) =>
            point !== null &&
            typeof point === "object" &&
            point.currency === currency,
        );
        const revenueSeries = buildPeriodSeries(
          startDate,
          endDate,
          granularity,
          currencyPoints,
          "amount",
        );
        return (
          <ChartCard
            key={currency}
            title={`Revenue Collection Trend · ${currency}`}
            description="Successful subscription payments collected, not projected revenue."
          >
            <LineChart
              data={revenueSeries}
              color="#0f766e"
              formatValue={(value) => formatAmount(value, currency)}
              formatAxisValue={(value) => {
                try {
                  return new Intl.NumberFormat(undefined, {
                    style: "currency",
                    currency,
                    notation: "compact",
                    maximumFractionDigits: 1,
                  }).format(value);
                } catch {
                  return String(value);
                }
              }}
              label={`Collected subscription revenue in ${currency} by period`}
            />
          </ChartCard>
        );
      }) : (
        <ChartCard
          title="Revenue Collection Trend"
          description="Successful subscription payments collected, not projected revenue."
        >
          <EmptyChart>No successful subscription payments in this range.</EmptyChart>
        </ChartCard>
      )}

      <ChartCard
        title="Plan Distribution"
        description="Current subscriptions grouped by plan."
      >
        <PlanDistribution points={planDistribution} />
      </ChartCard>
    </div>
  );
}
