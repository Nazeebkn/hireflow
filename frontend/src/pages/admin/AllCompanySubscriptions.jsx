import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  CalendarClock,
  ChevronLeft,
  ChevronRight,
  Layers,
  Menu,
  RefreshCw,
  Wallet,
  XCircle,
} from "lucide-react";

import AdminPageShell from "../../components/admin/dashboard/AdminPageShell";
import ConfirmActionDialog from "../../components/company/jobs/ConfirmActionDialog";
import { toast } from "sonner";
import {
  getAllCompanySubscriptions,
  scheduleAdminSubscriptionCancellation,
} from "../../services/admin/subscriptionService";
import {
  canScheduleSubscriptionCancellation,
  getCancellationActionErrorMessage,
  isCancellationScheduledResponse,
} from "./subscriptionStatusAction";

const PAGE_SIZE = 20;

function getErrorMessage(error) {
  const detail = error?.response?.data?.detail;
  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }
  return error?.message || "Company subscriptions could not be loaded.";
}

function formatLabel(value) {
  if (!value) {
    return "Not available";
  }
  return value
    .toLowerCase()
    .replace(/_/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function formatDate(value) {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) {
    return "—";
  }
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
  }).format(date);
}

function formatAmount(amount, currency) {
  if (amount === null || amount === undefined) {
    return "—";
  }
  const numericAmount = Number(amount);
  if (!Number.isFinite(numericAmount)) {
    return "—";
  }
  if (!currency) {
    return new Intl.NumberFormat(undefined, {
      maximumFractionDigits: 2,
    }).format(numericAmount);
  }
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
    }).format(numericAmount);
  } catch {
    return `${currency} ${amount}`;
  }
}

function getSubscriptionRowClasses(planName) {
  const plan = typeof planName === "string" ? planName.toUpperCase() : "";
  const planColors = {
    STARTER: "bg-blue-50 hover:bg-blue-100/80",
    GROWTH: "bg-purple-50 hover:bg-purple-100/80",
    BUSINESS: "bg-teal-50 hover:bg-teal-100/80",
  };
  return planColors[plan] || "bg-white hover:bg-slate-50";
}

function SubscriptionStatusBadge({ status }) {
  const statusStyles = {
    ACTIVE: "bg-success/10 text-success",
    PENDING: "bg-amber-50 text-amber-700",
    EXPIRED: "bg-gray-100 text-gray-600",
    CANCELLED: "bg-error/10 text-error",
  };
  return (
    <span
      className={`inline-flex whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold ${
        statusStyles[status] || "bg-gray-100 text-gray-600"
      }`}
    >
      {formatLabel(status)}
    </span>
  );
}

function validateSubscriptionsResponse(data) {
  if (
    !Array.isArray(data?.subscriptions) ||
    !data.subscriptions.every(
      (subscription) =>
        typeof subscription?.cancel_at_period_end === "boolean" &&
        (subscription.cancellation_requested_at === null ||
          typeof subscription.cancellation_requested_at === "string"),
    ) ||
    !Number.isSafeInteger(data?.summary?.total_subscriptions) ||
    !Number.isSafeInteger(data?.summary?.active_subscriptions) ||
    !Number.isSafeInteger(data?.summary?.expired_subscriptions) ||
    !Array.isArray(data?.summary?.total_revenue) ||
    !data.summary.total_revenue.every(
      (item) =>
        typeof item?.currency === "string" &&
        Number.isFinite(Number(item.amount)),
    ) ||
    !Number.isSafeInteger(data.total_count) ||
    !Number.isSafeInteger(data.current_page) ||
    !Number.isSafeInteger(data.page_size) ||
    !Number.isSafeInteger(data.total_pages)
  ) {
    throw new Error("The company subscriptions response was invalid.");
  }
  return data;
}

function SubscriptionKpiCard({
  title,
  value,
  description,
  icon: Icon,
  tone,
}) {
  return (
    <article
      className={`min-h-36 rounded-2xl border p-5 ${tone.card}`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-medium text-text-secondary">{title}</p>
          {value}
          <p className="mt-2 text-xs leading-5 text-text-secondary">
            {description}
          </p>
        </div>
        <span
          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${tone.icon}`}
        >
          <Icon aria-hidden="true" size={19} strokeWidth={2} />
        </span>
      </div>
    </article>
  );
}

function AllCompanySubscriptions() {
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [response, setResponse] = useState(null);
  const [currentPage, setCurrentPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState("");
  const [statusChange, setStatusChange] = useState(null);
  const [statusChangeSaving, setStatusChangeSaving] = useState(false);

  const requestSubscriptions = useCallback(async (page = 1) => {
    const data = await getAllCompanySubscriptions({
      page,
      pageSize: PAGE_SIZE,
    });
    return validateSubscriptionsResponse(data);
  }, []);

  const loadSubscriptions = useCallback(async (page = 1) => {
    setLoading(true);
    setErrorMessage("");
    try {
      const data = await requestSubscriptions(page);
      setResponse(data);
      setCurrentPage(data.current_page);
    } catch (error) {
      console.error("Failed to load all company subscriptions:", error);
      setErrorMessage(getErrorMessage(error));
    } finally {
      setLoading(false);
    }
  }, [requestSubscriptions]);

  const handleRequestCancellation = useCallback((subscription) => {
    setStatusChange({ subscription, errorMessage: "" });
  }, []);

  const handleConfirmCancellation = useCallback(async () => {
    if (!statusChange || statusChangeSaving) {
      return;
    }

    setStatusChangeSaving(true);
    try {
      const result = await scheduleAdminSubscriptionCancellation(
        statusChange.subscription.subscription_id,
      );
      if (!isCancellationScheduledResponse(result)) {
        throw new Error(
          result?.message ||
            "The subscription cancellation response was invalid.",
        );
      }

      setStatusChange(null);
      await loadSubscriptions(currentPage);
      toast.success(
        result.message ||
          "Cancellation scheduled for the end of the billing period.",
      );
    } catch (error) {
      console.error("Failed to schedule subscription cancellation:", error);
      setStatusChange((current) =>
        current
          ? {
              ...current,
              errorMessage: getCancellationActionErrorMessage(error),
            }
          : current,
      );
    } finally {
      setStatusChangeSaving(false);
    }
  }, [currentPage, loadSubscriptions, statusChange, statusChangeSaving]);

  useEffect(() => {
    let active = true;
    requestSubscriptions(1)
      .then((data) => {
        if (active) {
          setResponse(data);
          setCurrentPage(data.current_page);
        }
      })
      .catch((error) => {
        if (active) {
          console.error("Failed to load all company subscriptions:", error);
          setErrorMessage(getErrorMessage(error));
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, [requestSubscriptions]);

  const subscriptions = response?.subscriptions || [];
  const totalPages = response?.total_pages || 0;
  const firstResult = response?.total_count
    ? (currentPage - 1) * PAGE_SIZE + 1
    : 0;
  const lastResult = Math.min(
    currentPage * PAGE_SIZE,
    response?.total_count || 0,
  );
  const summary = response?.summary;
  const revenueRows = summary?.total_revenue || [];
  const kpiCards = [
    {
      title: "Total Subscriptions",
      value: (
        <p className="mt-3 text-3xl font-bold tracking-tight text-text">
          {summary ? summary.total_subscriptions.toLocaleString() : "—"}
        </p>
      ),
      description: "Across all companies",
      icon: Layers,
      tone: {
        card: "border-sky-100 bg-sky-50/60",
        icon: "bg-white text-sky-700",
      },
    },
    {
      title: "Active Subscriptions",
      value: (
        <p className="mt-3 text-3xl font-bold tracking-tight text-text">
          {summary ? summary.active_subscriptions.toLocaleString() : "—"}
        </p>
      ),
      description: "Currently active",
      icon: CheckCircle2,
      tone: {
        card: "border-emerald-100 bg-emerald-50/60",
        icon: "bg-white text-emerald-700",
      },
    },
    {
      title: "Expired Subscriptions",
      value: (
        <p className="mt-3 text-3xl font-bold tracking-tight text-text">
          {summary ? summary.expired_subscriptions.toLocaleString() : "—"}
        </p>
      ),
      description: "No longer active",
      icon: XCircle,
      tone: {
        card: "border-amber-100 bg-amber-50/60",
        icon: "bg-white text-amber-700",
      },
    },
    {
      title: "Total Revenue Collected",
      value: revenueRows.length ? (
        <div className="mt-3 space-y-1">
          {revenueRows.map(({ currency, amount }) => (
            <p key={currency} className="text-xl font-bold tracking-tight text-text">
              {formatAmount(amount, currency)}
            </p>
          ))}
        </div>
      ) : (
        <p className="mt-3 text-2xl font-bold tracking-tight text-text">
          {summary ? "0" : "—"}
        </p>
      ),
      description:
        summary && revenueRows.length === 0
          ? "No successful subscription payments"
          : "Successful subscription payments, by currency",
      icon: Wallet,
      tone: {
        card: "border-violet-100 bg-violet-50/60",
        icon: "bg-white text-violet-700",
      },
    },
  ];

  return (
    <AdminPageShell
      mobileSidebarOpen={mobileSidebarOpen}
      onMobileSidebarClose={() => setMobileSidebarOpen(false)}
    >
      <div className="mx-auto max-w-7xl">
        <div className="mb-8 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="text-sm font-semibold text-primary">Admin Portal</p>
            <h1 className="mt-2 text-2xl font-bold tracking-tight text-text sm:text-3xl">
              All Company Subscriptions
            </h1>
            <p className="mt-2 max-w-2xl text-sm leading-6 text-text-secondary">
              Review subscription plans and billing periods across companies.
            </p>
          </div>
          <div className="flex items-center gap-2 self-start">
            <button
              type="button"
              onClick={() => setMobileSidebarOpen(true)}
              aria-expanded={mobileSidebarOpen}
              aria-controls="admin-sidebar-navigation"
              className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border border-border bg-surface px-4 py-2.5 text-sm font-semibold text-text transition hover:bg-background md:hidden"
            >
              <Menu aria-hidden="true" size={17} />
              Menu
            </button>
            <button
              type="button"
              onClick={() => void loadSubscriptions(currentPage)}
              disabled={loading}
              className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border border-border bg-surface px-4 py-2.5 text-sm font-semibold text-primary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-60"
            >
              <RefreshCw
                aria-hidden="true"
                className={loading ? "animate-spin" : ""}
                size={17}
              />
              Refresh
            </button>
          </div>
        </div>

        <section
          aria-label="Subscription summary"
          aria-busy={loading}
          className="mb-8 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4"
        >
          {kpiCards.map((card) => (
            <SubscriptionKpiCard key={card.title} {...card} />
          ))}
        </section>

        {errorMessage && (
          <div
            role="alert"
            className="mb-5 flex flex-col gap-3 rounded-xl border border-error/20 bg-error/5 p-4 sm:flex-row sm:items-center sm:justify-between"
          >
            <p className="text-sm leading-6 text-error">{errorMessage}</p>
            <button
              type="button"
              onClick={() => void loadSubscriptions(currentPage)}
              disabled={loading}
              className="inline-flex min-h-9 shrink-0 items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-60"
            >
              Try again
            </button>
          </div>
        )}

        <section
          aria-label="All company subscriptions"
          aria-busy={loading}
          className="overflow-hidden rounded-2xl border border-border bg-surface shadow-sm"
        >
          {loading && !response ? (
            <div
              role="status"
              aria-live="polite"
              className="flex min-h-64 items-center justify-center gap-3 px-5 py-10 text-sm text-text-secondary"
            >
              <span className="h-5 w-5 animate-spin rounded-full border-2 border-primary/20 border-t-primary" />
              Loading company subscriptions...
            </div>
          ) : errorMessage && !response ? (
            <div
              role="status"
              className="flex min-h-64 items-center justify-center px-6 text-center text-sm text-text-secondary"
            >
              Unable to display company subscriptions.
            </div>
          ) : !loading && response?.total_count === 0 ? (
            <div className="flex min-h-64 flex-col items-center justify-center px-6 text-center">
              <h2 className="text-base font-semibold text-text">
                No company subscriptions found
              </h2>
              <p className="mt-1 text-sm text-text-secondary">
                Subscription records will appear here when available.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-[1250px] divide-y divide-slate-200">
                <thead className="bg-slate-50">
                  <tr>
                    {[
                      "Company",
                      "Plan",
                      "Billing Interval",
                      "Status",
                      "Start Date",
                      "Ending Period",
                      "Next Billing",
                      "Amount",
                      "Action",
                    ].map((heading) => (
                      <th
                        key={heading}
                        scope="col"
                        className="whitespace-nowrap px-5 py-4 text-left text-xs font-semibold uppercase tracking-wide text-text-secondary"
                      >
                        {heading}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {subscriptions.map((subscription) => (
                    <tr
                      key={subscription.subscription_id}
                      className={`${getSubscriptionRowClasses(
                        subscription.plan_name,
                      )} transition-colors`}
                    >
                      <td className="align-middle px-5 py-4 text-sm font-semibold text-text">
                        {subscription.company_name || "Company unavailable"}
                      </td>
                      <td className="align-middle whitespace-nowrap px-5 py-4 text-sm text-text">
                        {formatLabel(subscription.plan_name)}
                      </td>
                      <td className="align-middle whitespace-nowrap px-5 py-4 text-sm text-text-secondary">
                        {formatLabel(subscription.billing_interval)}
                      </td>
                      <td className="align-middle px-5 py-4">
                        <SubscriptionStatusBadge status={subscription.status} />
                      </td>
                      <td className="align-middle whitespace-nowrap px-5 py-4 text-sm text-text-secondary">
                        {formatDate(subscription.start_date)}
                      </td>
                      <td className="align-middle whitespace-nowrap px-5 py-4 text-sm text-text-secondary">
                        {formatDate(subscription.current_period_end)}
                      </td>
                      <td className="align-middle whitespace-nowrap px-5 py-4 text-sm text-text-secondary">
                        {formatDate(subscription.next_billing_date)}
                      </td>
                      <td className="align-middle whitespace-nowrap px-5 py-4 text-sm font-bold text-text">
                        {formatAmount(subscription.amount, subscription.currency)}
                      </td>
                      <td className="align-middle whitespace-nowrap px-5 py-4">
                        {subscription.status === "ACTIVE" ? (
                          !canScheduleSubscriptionCancellation(
                            subscription,
                          ) ? (
                            <span className="inline-flex items-center gap-1.5 rounded-lg bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800">
                              <CalendarClock aria-hidden="true" size={15} />
                              Scheduled
                            </span>
                          ) : (
                            <button
                              type="button"
                              onClick={() =>
                                handleRequestCancellation(subscription)
                              }
                              className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg border border-amber-200 bg-white px-3 py-2 text-xs font-semibold text-amber-800 transition hover:bg-amber-50"
                            >
                              <CalendarClock aria-hidden="true" size={15} />
                              Schedule cancellation
                            </button>
                          )
                        ) : (
                          <span className="text-sm text-text-secondary">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {response && totalPages > 0 && (
            <footer className="flex flex-col gap-3 border-t border-border px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
              <p className="text-sm text-text-secondary">
                Showing {firstResult}–{lastResult} of {response.total_count}
                <span className="mx-1.5 text-border">·</span>
                Page {currentPage} of {totalPages}
              </p>
              <div className="flex items-center justify-between gap-2 sm:justify-end">
                <button
                  type="button"
                  onClick={() => void loadSubscriptions(currentPage - 1)}
                  disabled={loading || currentPage <= 1}
                  className="inline-flex min-h-10 items-center justify-center gap-1 rounded-lg border border-border px-3 py-2 text-sm font-semibold text-text transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <ChevronLeft aria-hidden="true" size={16} />
                  Previous
                </button>
                <button
                  type="button"
                  onClick={() => void loadSubscriptions(currentPage + 1)}
                  disabled={loading || currentPage >= totalPages}
                  className="inline-flex min-h-10 items-center justify-center gap-1 rounded-lg border border-border px-3 py-2 text-sm font-semibold text-text transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Next
                  <ChevronRight aria-hidden="true" size={16} />
                </button>
              </div>
            </footer>
          )}
        </section>
      </div>
      {statusChange && (
        <ConfirmActionDialog
          open
          title={`Schedule cancellation for ${
            statusChange.subscription.company_name || "this company"
          }?`}
          message="The subscription will remain active until the current billing period ends. Its status will then be updated by the normal expiry process."
          confirmLabel="Schedule cancellation"
          cancelLabel="Keep active"
          loading={statusChangeSaving}
          loadingLabel="Scheduling..."
          error={statusChange.errorMessage}
          confirmButtonClassName="rounded-lg bg-error px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-error/90 disabled:opacity-60"
          onConfirm={handleConfirmCancellation}
          onCancel={() => setStatusChange(null)}
        />
      )}
    </AdminPageShell>
  );
}

export default AllCompanySubscriptions;
