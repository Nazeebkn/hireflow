import { useEffect, useMemo, useState } from "react";
import {
  BarChart3,
  CalendarDays,
  CheckCircle2,
  CircleDollarSign,
  CreditCard,
  Menu,
  RefreshCw,
  SlidersHorizontal,
  XCircle,
} from "lucide-react";

import AdminPageShell from "../../components/admin/dashboard/AdminPageShell";
import { getAdminSubscriptionAnalytics } from "../../services/admin/subscriptionService";
import SubscriptionAnalyticsCharts from "./SubscriptionAnalyticsCharts";
import {
  buildAnalyticsFilters,
  getAnalyticsErrorMessage,
  getAnalyticsViewState,
  getDefaultAnalyticsDateRange,
  validateAnalyticsResponse,
} from "./subscriptionAnalyticsState";

function formatAmount(amount, currency) {
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
      maximumFractionDigits: 2,
    }).format(Number(amount));
  } catch {
    return `${currency} ${amount}`;
  }
}

function KpiCard({ title, description, icon: Icon, tone, children }) {
  return (
    <article
      className={`min-h-36 rounded-2xl border p-5 ${tone}`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-medium text-slate-600">{title}</p>
          <div className="mt-3 min-h-9 text-2xl font-bold tracking-tight text-slate-900">
            {children}
          </div>
          <p className="mt-2 text-xs leading-5 text-slate-500">
            {description}
          </p>
        </div>
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white text-primary shadow-sm">
          <Icon aria-hidden="true" size={19} />
        </span>
      </div>
    </article>
  );
}

function KpiSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading analytics summary"
      className="h-36 animate-pulse rounded-2xl border border-slate-200 bg-slate-100"
    />
  );
}

function RevenueValue({ summary, revenueRows }) {
  if (!summary) {
    return "—";
  }
  if (!revenueRows.length) {
    return <span className="text-lg">No collected revenue</span>;
  }
  return (
    <div className="space-y-1">
      {revenueRows.map(({ currency, amount }) => (
        <p key={currency} className="text-lg leading-6">
          {formatAmount(amount, currency)}
        </p>
      ))}
    </div>
  );
}

function ChartSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading subscription analytics charts"
      className="h-80 animate-pulse rounded-2xl border border-slate-200 bg-slate-100"
    />
  );
}

function SubscriptionAnalytics() {
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [filters, setFilters] = useState(() => ({
    ...getDefaultAnalyticsDateRange(),
    granularity: "MONTHLY",
    status: "",
    plan: "",
  }));
  const [analytics, setAnalytics] = useState(null);
  const [loadedFilterKey, setLoadedFilterKey] = useState("");
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState("");
  const [refreshVersion, setRefreshVersion] = useState(0);
  const filterKey = useMemo(() => JSON.stringify(filters), [filters]);
  const isCurrentResponse = loadedFilterKey === filterKey;
  const viewState = getAnalyticsViewState({
    isCurrentResponse,
    loading,
    errorMessage,
  });

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    getAdminSubscriptionAnalytics({
      filters: buildAnalyticsFilters(filters),
      signal: controller.signal,
    })
      .then(validateAnalyticsResponse)
      .then((data) => {
        if (active) {
          setAnalytics(data);
          setLoadedFilterKey(filterKey);
        }
      })
      .catch((error) => {
        if (active && !controller.signal.aborted) {
          console.error("Failed to load subscription analytics:", error);
          setErrorMessage(getAnalyticsErrorMessage(error));
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [filters, filterKey, refreshVersion]);

  const handleFilterChange = (event) => {
    const { name, value } = event.target;
    if ((name === "startDate" || name === "endDate") && !value) {
      return;
    }
    setLoading(true);
    setErrorMessage("");
    setFilters((current) => ({ ...current, [name]: value }));
  };
  const handleRefresh = () => {
    setLoading(true);
    setErrorMessage("");
    setRefreshVersion((version) => version + 1);
  };
  const currentAnalytics = isCurrentResponse ? analytics : null;
  const summary = currentAnalytics?.summary;
  const revenueRows = summary?.total_revenue || [];

  return (
    <AdminPageShell
      mobileSidebarOpen={mobileSidebarOpen}
      onMobileSidebarClose={() => setMobileSidebarOpen(false)}
    >
      <div className="mx-auto max-w-7xl">
        <header className="mb-7 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="text-sm font-semibold text-primary">Admin Portal</p>
            <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
              Subscription Analytics
            </h1>
            <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">
              Explore subscription activity and successful payment collections
              across companies.
            </p>
          </div>
          <div className="flex items-center gap-2 self-start">
            <button
              type="button"
              onClick={() => setMobileSidebarOpen(true)}
              aria-expanded={mobileSidebarOpen}
              aria-controls="admin-sidebar-navigation"
              className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 md:hidden"
            >
              <Menu aria-hidden="true" size={17} />
              Menu
            </button>
            <button
              type="button"
              onClick={handleRefresh}
              disabled={loading}
              className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-primary transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <RefreshCw
                aria-hidden="true"
                className={loading ? "animate-spin" : ""}
                size={17}
              />
              Refresh
            </button>
          </div>
        </header>

        <section
          aria-label="Analytics filters"
          className="mb-7 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5"
        >
          <div className="mb-4 flex items-center gap-2">
            <SlidersHorizontal
              aria-hidden="true"
              size={17}
              className="text-primary"
            />
            <h2 className="text-sm font-semibold text-slate-900">
              Filter analytics
            </h2>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <label className="text-xs font-medium text-slate-600">
              Start date
              <span className="relative mt-1.5 block">
                <CalendarDays
                  aria-hidden="true"
                  size={15}
                  className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400"
                />
                <input
                  type="date"
                  name="startDate"
                  value={filters.startDate}
                  onChange={handleFilterChange}
                  className="min-h-11 w-full rounded-xl border border-slate-200 bg-white pl-9 pr-3 text-sm text-slate-800 outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/10"
                />
              </span>
            </label>
            <label className="text-xs font-medium text-slate-600">
              End date
              <span className="relative mt-1.5 block">
                <CalendarDays
                  aria-hidden="true"
                  size={15}
                  className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400"
                />
                <input
                  type="date"
                  name="endDate"
                  value={filters.endDate}
                  onChange={handleFilterChange}
                  className="min-h-11 w-full rounded-xl border border-slate-200 bg-white pl-9 pr-3 text-sm text-slate-800 outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/10"
                />
              </span>
            </label>
            <label className="text-xs font-medium text-slate-600">
              Chart interval
              <select
                name="granularity"
                value={filters.granularity}
                onChange={handleFilterChange}
                className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800 outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/10"
              >
                <option value="MONTHLY">Monthly</option>
                <option value="YEARLY">Yearly</option>
              </select>
            </label>
            <label className="text-xs font-medium text-slate-600">
              Subscription status
              <select
                name="status"
                value={filters.status}
                onChange={handleFilterChange}
                className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800 outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/10"
              >
                <option value="">All statuses</option>
                {(analytics?.filter_options?.statuses || []).map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-xs font-medium text-slate-600">
              Plan
              <select
                name="plan"
                value={filters.plan}
                onChange={handleFilterChange}
                className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800 outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/10"
              >
                <option value="">All plans</option>
                {(analytics?.filter_options?.plans || []).map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <p className="mt-3 text-xs leading-5 text-slate-500">
            Date range uses local calendar dates. Subscription counts and growth
            use creation date; revenue uses payment date, falling back to
            creation date when no payment date is recorded. Status filters use
            the current subscription status; plan filters use each payment’s
            plan snapshot where available.
          </p>
        </section>

        {errorMessage && (
          <div
            role="alert"
            className="mb-5 flex flex-col gap-3 rounded-xl border border-red-200 bg-red-50 p-4 sm:flex-row sm:items-center sm:justify-between"
          >
            <p className="text-sm leading-6 text-red-700">{errorMessage}</p>
            <button
              type="button"
              onClick={handleRefresh}
              disabled={loading}
              className="inline-flex min-h-9 shrink-0 items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition hover:bg-primary/90 disabled:opacity-60"
            >
              Try again
            </button>
          </div>
        )}

        <section
          aria-label="Subscription analytics summary"
          aria-busy={loading}
          className="mb-7 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4"
        >
          {viewState === "loading" ? (
            Array.from({ length: 4 }, (_item, index) => (
              <KpiSkeleton key={index} />
            ))
          ) : (
            <>
              <KpiCard
                title="Total Subscriptions"
                description="Created in the selected date range."
                icon={CreditCard}
                tone="border-sky-100 bg-sky-50/70"
              >
                {summary?.total_subscriptions.toLocaleString() ?? "—"}
              </KpiCard>
              <KpiCard
                title="Active Subscriptions"
                description="Currently active subscriptions in the filtered set."
                icon={CheckCircle2}
                tone="border-emerald-100 bg-emerald-50/70"
              >
                {summary?.active_subscriptions.toLocaleString() ?? "—"}
              </KpiCard>
              <KpiCard
                title="Expired Subscriptions"
                description="Expired subscriptions in the filtered set."
                icon={XCircle}
                tone="border-amber-100 bg-amber-50/70"
              >
                {summary?.expired_subscriptions.toLocaleString() ?? "—"}
              </KpiCard>
              <KpiCard
                title="Total Revenue Collected"
                description="Successful subscription payments, shown separately by currency."
                icon={CircleDollarSign}
                tone="border-violet-100 bg-violet-50/70"
              >
                <RevenueValue summary={summary} revenueRows={revenueRows} />
              </KpiCard>
            </>
          )}
        </section>

        <p className="mb-5 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs leading-5 text-slate-600">
          Revenue includes successful subscription, upgrade, and downgrade
          payment records at their recorded full amount. Fully refunded records
          are excluded; partial refund amounts are not separately persisted by
          the current payment model.
        </p>

        {viewState === "loading" ? (
          <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
            {Array.from({ length: 4 }, (_item, index) => (
              <ChartSkeleton key={index} />
            ))}
          </div>
        ) : currentAnalytics ? (
          <SubscriptionAnalyticsCharts
            analytics={currentAnalytics}
            startDate={filters.startDate}
            endDate={filters.endDate}
            granularity={filters.granularity}
          />
        ) : viewState !== "error" ? (
          <div className="rounded-2xl border border-slate-200 bg-white px-6 py-14 text-center text-sm text-slate-500">
            <BarChart3
              aria-hidden="true"
              size={28}
              className="mx-auto mb-3 text-slate-400"
            />
            Loading subscription analytics...
          </div>
        ) : (
          <div className="rounded-2xl border border-slate-200 bg-white px-6 py-14 text-center text-sm text-slate-500">
            Analytics are unavailable until the request succeeds.
          </div>
        )}
      </div>
    </AdminPageShell>
  );
}

export default SubscriptionAnalytics;
