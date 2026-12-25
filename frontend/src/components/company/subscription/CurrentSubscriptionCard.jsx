import { useEffect, useState } from "react";
import { CalendarDays, Sparkles } from "lucide-react";

import {
  formatDowngradeDate,
  isCancellableDowngrade,
} from "../../../pages/company/planDowngradeState";
import {
  formatReactivationTime,
  getSubscriptionReactivationState,
} from "../../../pages/company/subscriptionReactivationState";

function formatValue(value) {
  return String(value ?? "")
    .toLowerCase()
    .replace(/_/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function formatPrice(price, currency) {
  if (price == null || !currency) {
    return "Price unavailable";
  }

  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
    }).format(Number(price));
  } catch {
    return `${currency} ${price}`;
  }
}

function parseDate(value) {
  if (typeof value !== "string" || !value.trim()) {
    return null;
  }

  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

function formatDate(value) {
  const date = parseDate(value);
  if (!date) {
    return null;
  }

  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return new Intl.DateTimeFormat(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone,
  }).format(date);
}

function getRemainingDays(value) {
  const date = parseDate(value);
  if (!date) {
    return null;
  }

  const millisecondsPerDay = 24 * 60 * 60 * 1000;
  return Math.max(
    0,
    Math.ceil((date.getTime() - Date.now()) / millisecondsPerDay)
  );
}

function getStatusPresentation(status, remainingDays) {
  if (status === "ACTIVE") {
    const isExpiringSoon = remainingDays !== null && remainingDays <= 7;
    return {
      label: isExpiringSoon ? "Expiring Soon" : "Active",
      className: isExpiringSoon
        ? "bg-amber-50 text-amber-700"
        : "bg-success/10 text-success",
    };
  }

  const presentations = {
    EXPIRED: {
      label: "Expired",
      className: "bg-error/10 text-error",
    },
    PENDING: {
      label: "Payment Pending",
      className: "bg-amber-50 text-amber-700",
    },
    CANCELLED: {
      label: "Cancelled",
      className: "bg-gray-100 text-gray-600",
    },
  };

  return presentations[status] || {
    label: formatValue(status) || "Status unavailable",
    className: "bg-gray-100 text-gray-600",
  };
}

function getNonNegativeNumber(value) {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  const numericValue = Number(value);
  return Number.isFinite(numericValue) && numericValue >= 0
    ? numericValue
    : null;
}

function UsageMeter({ label, used, limit }) {
  const usedValue = getNonNegativeNumber(used);
  const limitValue = getNonNegativeNumber(limit);
  const canShowProgress =
    usedValue !== null && limitValue !== null && limitValue > 0;
  const progress = canShowProgress
    ? Math.min(100, (usedValue / limitValue) * 100)
    : 0;

  return (
    <div className="rounded-xl border border-border bg-background/50 p-4">
      <dt className="text-xs font-medium text-text-secondary">{label}</dt>
      <dd className="mt-1 text-sm font-semibold text-text">
        {usedValue?.toLocaleString() ?? "—"} /{" "}
        {limitValue?.toLocaleString() ?? "—"}
      </dd>
      {canShowProgress && (
        <div
          role="progressbar"
          aria-label={label}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(progress)}
          aria-valuetext={`${usedValue} of ${limitValue} used`}
          className="mt-3 h-2 overflow-hidden rounded-full bg-primary/10"
        >
          <div
            className="h-full rounded-full bg-primary transition-[width]"
            style={{ width: `${progress}%` }}
          />
        </div>
      )}
    </div>
  );
}

function CurrentSubscriptionCard({
  subscription,
  loading,
  error,
  onRetry,
  cancellationStatus,
  cancellationStatusError,
  cancellationSubmitting,
  onRequestCancellation,
  reactivationSubmitting,
  onRequestReactivation,
  downgrade,
  downgradeStatusLoading,
  downgradeStatusError,
  downgradeCancellationSubmitting,
  onCancelDowngrade,
}) {
  const [currentTime, setCurrentTime] = useState(() => Date.now());
  useEffect(() => {
    if (
      subscription?.status !== "ACTIVE" ||
      cancellationStatus?.status !== "ACTIVE" ||
      cancellationStatus.cancellation_scheduled !== true ||
      typeof cancellationStatus.cancellation_requested_at !== "string"
    ) {
      return undefined;
    }

    const intervalId = window.setInterval(
      () => setCurrentTime(Date.now()),
      1000
    );
    return () => window.clearInterval(intervalId);
  }, [
    subscription?.id,
    subscription?.status,
    cancellationStatus?.status,
    cancellationStatus?.cancellation_scheduled,
    cancellationStatus?.cancellation_requested_at,
  ]);

  if (loading) {
    return (
      <section
        aria-live="polite"
        className="rounded-2xl border border-border bg-surface p-6 shadow-sm"
      >
        <div className="flex items-center gap-3">
          <div className="h-5 w-5 animate-spin rounded-full border-2 border-primary/20 border-t-primary" />
          <p className="text-sm font-medium text-text-secondary">
            Checking your current subscription...
          </p>
        </div>
      </section>
    );
  }

  if (error) {
    return (
      <section
        role="alert"
        className="rounded-2xl border border-error/20 bg-surface p-6 shadow-sm"
      >
        <h2 className="text-base font-semibold text-text">
          Current subscription could not be loaded
        </h2>
        <p className="mt-1 text-sm leading-6 text-text-secondary">{error}</p>
        <button
          type="button"
          onClick={onRetry}
          className="mt-4 inline-flex min-h-10 items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition hover:bg-primary-hover"
        >
          Retry
        </button>
      </section>
    );
  }

  if (!subscription) {
    return (
      <section className="rounded-2xl border border-border bg-surface p-6 shadow-sm sm:p-7">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-primary">
              Current subscription
            </p>
            <h2 className="mt-1 text-lg font-bold text-text">
              No active subscription
            </h2>
            <p className="mt-1 text-sm leading-6 text-text-secondary">
              Select an available plan to create a pending subscription.
            </p>
          </div>
          <span className="inline-flex w-fit rounded-full bg-gray-100 px-3 py-1 text-xs font-semibold text-gray-600">
            Not subscribed
          </span>
        </div>
      </section>
    );
  }

  const startDate = formatDate(subscription.start_date);
  const endDate = formatDate(subscription.end_date);
  const remainingDays = getRemainingDays(subscription.end_date);
  const statusPresentation = getStatusPresentation(
    subscription.status,
    remainingDays
  );
  const remainingDaysLabel =
    remainingDays === null
      ? "Not available"
      : `${remainingDays} day${remainingDays === 1 ? "" : "s"} remaining`;
  const reactivationState = getSubscriptionReactivationState(
    subscription,
    cancellationStatus,
    currentTime
  );
  const pendingDowngrade =
    downgrade?.status === "PENDING" &&
    downgrade.subscription_id === subscription.id &&
    downgrade.payment_status === "SUCCESS"
      ? downgrade
      : null;
  const canCancelDowngrade =
    subscription.status === "ACTIVE" &&
    !downgradeStatusError &&
    isCancellableDowngrade(downgrade, subscription.id);
  const downgradePaymentFailed =
    downgrade?.subscription_id === subscription.id &&
    downgrade.status === "PAYMENT_FAILED";
  const downgradeNeedsReview =
    downgrade?.subscription_id === subscription.id &&
    downgrade.status === "MANUAL_REVIEW";
  const downgradeCapturePending =
    downgrade?.subscription_id === subscription.id &&
    downgrade.status === "CAPTURED";

  return (
    <section className="rounded-2xl border border-primary/20 bg-surface p-6 shadow-sm sm:p-7">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-primary">
            Current subscription
          </p>
          <h2 className="mt-1 text-xl font-bold text-text">
            {formatValue(subscription.plan_name) || "Subscription"}
          </h2>
          <p className="mt-1 text-sm text-text-secondary">
            {formatPrice(
              subscription.plan_price,
              subscription.plan_currency
            )}
            {subscription.billing_interval
              ? ` / ${formatValue(subscription.billing_interval).toLowerCase()}`
              : ""}
          </p>
        </div>
        <span
          className={`inline-flex w-fit items-center rounded-full px-3 py-1 text-xs font-semibold ${statusPresentation.className}`}
        >
          {statusPresentation.label}
        </span>
      </div>

      <dl className="mt-6 grid grid-cols-1 gap-4 border-t border-border pt-5 sm:grid-cols-2 lg:grid-cols-4">
        <div className="flex items-start gap-3">
          <CalendarDays
            aria-hidden="true"
            className="mt-0.5 shrink-0 text-primary"
            size={18}
          />
          <div>
            <dt className="text-xs font-medium text-text-secondary">
              Start date
            </dt>
            <dd className="mt-1 text-sm font-semibold text-text">
              {startDate || "Not available"}
            </dd>
          </div>
        </div>
        <div className="flex items-start gap-3">
          <CalendarDays
            aria-hidden="true"
            className="mt-0.5 shrink-0 text-primary"
            size={18}
          />
          <div>
            <dt className="text-xs font-medium text-text-secondary">
              Expiry date
            </dt>
            <dd className="mt-1 text-sm font-semibold text-text">
              {endDate || "Not available"}
            </dd>
          </div>
        </div>
        <div>
          <dt className="text-xs font-medium text-text-secondary">
            Remaining days
          </dt>
          <dd className="mt-1 text-sm font-semibold text-text">
            {remainingDaysLabel}
          </dd>
        </div>
      </dl>

      <section
        aria-labelledby="subscription-usage-heading"
        className="mt-6 border-t border-border pt-5"
      >
        <h3
          id="subscription-usage-heading"
          className="flex items-center gap-2 text-sm font-bold text-text"
        >
          <Sparkles aria-hidden="true" className="text-primary" size={17} />
          Usage and limits
        </h3>
        <dl className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {(subscription.active_job_limit != null ||
            subscription.usage?.active_jobs != null) && (
            <UsageMeter
              label="Active jobs"
              used={subscription.usage?.active_jobs}
              limit={subscription.active_job_limit}
            />
          )}
          {(subscription.monthly_publication_limit != null ||
            subscription.usage?.publications_used != null) && (
            <UsageMeter
              label="Publications this period"
              used={subscription.usage?.publications_used}
              limit={subscription.monthly_publication_limit}
            />
          )}
          {(subscription.monthly_ai_credit_allowance != null ||
            subscription.usage?.monthly_ai_credits_used != null) && (
            <UsageMeter
              label="Monthly AI credits used"
              used={subscription.usage?.monthly_ai_credits_used}
              limit={subscription.monthly_ai_credit_allowance}
            />
          )}
        </dl>

        {subscription.usage && (
          <dl className="mt-3 grid gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-border bg-background/50 p-4">
              <dt className="text-xs font-medium text-text-secondary">
                Monthly AI credits remaining
              </dt>
              <dd className="mt-1 text-sm font-semibold text-text">
                {subscription.usage.monthly_ai_credits_remaining}
              </dd>
            </div>
            <div className="rounded-xl border border-border bg-background/50 p-4">
              <dt className="text-xs font-medium text-text-secondary">
                Purchased AI credits remaining
              </dt>
              <dd className="mt-1 text-sm font-semibold text-text">
                {subscription.usage.purchased_ai_credits_remaining}
              </dd>
            </div>
          </dl>
        )}
      </section>

      {subscription.status === "EXPIRED" && (
        <p
          role="status"
          className="mt-5 rounded-xl border border-error/20 bg-error/5 px-4 py-3 text-sm font-medium text-error"
        >
          This subscription has expired.
        </p>
      )}

      {subscription.status === "ACTIVE" &&
        cancellationStatus?.status === "ACTIVE" &&
        cancellationStatus.cancellation_scheduled && (
          <section
            aria-label="Scheduled subscription cancellation"
            className="mt-5 rounded-xl border border-primary/20 bg-primary/5 px-4 py-4"
            role="status"
          >
            <h3 className="text-sm font-bold text-primary">
              Cancellation Scheduled
            </h3>
            <dl className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <dt className="text-xs font-medium text-text-secondary">
                  Cancellation requested
                </dt>
                <dd className="mt-1 text-sm font-semibold text-text">
                  {formatDate(cancellationStatus.cancellation_requested_at) ||
                    "Not available"}
                </dd>
              </div>
              <div>
                <dt className="text-xs font-medium text-text-secondary">
                  Effective cancellation date
                </dt>
                <dd className="mt-1 text-sm font-semibold text-text">
                  {formatDate(cancellationStatus.effective_at) ||
                    "Not available"}
                </dd>
              </div>
            </dl>
            <p className="mt-3 text-sm leading-6 text-text-secondary">
              Your subscription remains active, and access and benefits
              continue until the effective cancellation date.
            </p>
            {
              <>
                {reactivationState.eligible && (
                  <div className="mt-4">
                    <p
                      className="text-sm font-medium text-text"
                      aria-live="polite"
                    >
                      Reactivation available for{" "}
                      {formatReactivationTime(reactivationState.remainingMs)}.
                    </p>
                    {onRequestReactivation && (
                      <button
                        type="button"
                        onClick={onRequestReactivation}
                        disabled={reactivationSubmitting}
                        className="mt-3 inline-flex min-h-10 items-center justify-center rounded-lg border border-primary/30 bg-surface px-4 py-2 text-sm font-semibold text-primary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-60"
                      >
                        Reactivate Subscription
                      </button>
                    )}
                  </div>
                )}
                {reactivationState.reason === "window_expired" && (
                  <p
                    role="status"
                    className="mt-4 text-sm font-medium text-error"
                  >
                    The 24-hour window has ended. Reactivation is no longer
                    available.
                  </p>
                )}
                {reactivationState.reason === "expired" && (
                  <p
                    role="status"
                    className="mt-4 text-sm font-medium text-error"
                  >
                    The subscription has expired. Reactivation is no longer
                    available.
                  </p>
                )}
                {reactivationState.reason === "invalid_timestamp" && (
                  <p
                    role="alert"
                    className="mt-4 text-sm font-medium text-error"
                  >
                    The reactivation window could not be verified. Refresh
                    subscription status to try again.
                  </p>
                )}
                {reactivationState.reason === "expiry_unavailable" && (
                  <p
                    role="alert"
                    className="mt-4 text-sm font-medium text-error"
                  >
                    The subscription expiry could not be verified. Reactivation
                    is unavailable.
                  </p>
                )}
              </>
            }
          </section>
        )}

      {pendingDowngrade && (
        <section
          aria-label="Scheduled plan downgrade"
          className="mt-5 rounded-xl border border-primary/20 bg-primary/5 px-4 py-4"
          role="status"
        >
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
            <div>
              <h3 className="text-sm font-bold text-primary">
                Plan Downgrade Scheduled
              </h3>
              <p className="mt-1 text-sm leading-6 text-text-secondary">
                Your current {formatValue(subscription.plan_name)} plan remains
                active. The change to{" "}
                {formatValue(pendingDowngrade.target_plan.name)} will happen
                automatically on the effective date.
              </p>
            </div>
            <span className="inline-flex w-fit rounded-full bg-primary/10 px-3 py-1 text-xs font-semibold text-primary">
              {formatValue(pendingDowngrade.status)}
            </span>
          </div>
          <dl className="mt-4 grid grid-cols-1 gap-3 border-t border-primary/10 pt-4 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <dt className="text-xs font-medium text-text-secondary">
                Target plan
              </dt>
              <dd className="mt-1 text-sm font-semibold text-text">
                {formatValue(pendingDowngrade.target_plan.name)}{" "}
                {pendingDowngrade.target_plan.billing_interval
                  ? `/ ${formatValue(
                      pendingDowngrade.target_plan.billing_interval
                    ).toLowerCase()}`
                  : ""}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-text-secondary">
                Effective date
              </dt>
              <dd className="mt-1 text-sm font-semibold text-text">
                {formatDowngradeDate(pendingDowngrade.effective_at)}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-text-secondary">
                First target period paid
              </dt>
              <dd className="mt-1 text-sm font-semibold text-text">
                {formatPrice(
                  pendingDowngrade.payment_amount,
                  pendingDowngrade.payment_currency
                )}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-text-secondary">
                Payment verified
              </dt>
              <dd className="mt-1 text-sm font-semibold text-text">
                {formatDate(pendingDowngrade.payment_verified_at) ||
                  "Verified"}
              </dd>
            </div>
          </dl>
          {downgradeStatusLoading && (
            <p className="mt-3 text-xs text-text-secondary" aria-live="polite">
              Checking the latest downgrade status...
            </p>
          )}
          {canCancelDowngrade && onCancelDowngrade && (
            <button
              type="button"
              onClick={onCancelDowngrade}
              disabled={downgradeCancellationSubmitting}
              className="mt-4 inline-flex min-h-10 items-center justify-center rounded-lg border border-primary/30 bg-surface px-4 py-2 text-sm font-semibold text-primary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-60"
            >
              Cancel Downgrade
            </button>
          )}
        </section>
      )}

      {downgradePaymentFailed && (
        <p
          role="status"
          className="mt-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-6 text-amber-800"
        >
          The downgrade payment failed, so no plan change was scheduled. You
          can select a lower-tier plan to start a new payment attempt.
        </p>
      )}

      {downgradeNeedsReview && (
        <p
          role="alert"
          className="mt-5 rounded-xl border border-error/20 bg-error/5 px-4 py-3 text-sm leading-6 text-error"
        >
          {downgrade.resolution_reason ||
            "The downgrade payment requires support review. Your current plan remains active."}
        </p>
      )}

      {downgradeCapturePending && (
        <p
          role="status"
          className="mt-5 rounded-xl border border-primary/20 bg-primary/5 px-4 py-3 text-sm leading-6 text-text-secondary"
        >
          Payment was captured, but the downgrade is not yet confirmed as
          scheduled. Your current plan remains active while payment status is
          reconciled.
        </p>
      )}

      {subscription.status === "ACTIVE" &&
        !pendingDowngrade &&
        downgradeStatusLoading && (
          <p className="mt-5 text-sm text-text-secondary" aria-live="polite">
            Checking for a scheduled downgrade...
          </p>
        )}

      {subscription.status === "ACTIVE" && downgradeStatusError && (
        <div
          role="alert"
          className="mt-5 rounded-xl border border-error/20 bg-error/5 px-4 py-3 text-sm leading-6 text-error"
        >
          Downgrade status could not be verified. {downgradeStatusError}
          <button
            type="button"
            onClick={onRetry}
            className="ml-1 font-semibold underline"
          >
            Retry status check
          </button>
        </div>
      )}

      {subscription.status === "ACTIVE" && cancellationStatusError && (
        <p
          role="alert"
          className="mt-5 rounded-xl border border-error/20 bg-error/5 px-4 py-3 text-sm leading-6 text-error"
        >
          Cancellation status could not be verified. {cancellationStatusError}
          The cancellation action is unavailable until it can be checked.
        </p>
      )}

      {subscription.status === "ACTIVE" &&
        cancellationStatus?.status === "ACTIVE" &&
        cancellationStatus.cancellation_scheduled === false &&
        !cancellationStatusError &&
        onRequestCancellation && (
          <button
            type="button"
            onClick={onRequestCancellation}
            disabled={cancellationSubmitting}
            className="mt-5 inline-flex min-h-11 items-center justify-center rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-60"
          >
            Cancel Subscription
          </button>
        )}
    </section>
  );
}

export default CurrentSubscriptionCard;
