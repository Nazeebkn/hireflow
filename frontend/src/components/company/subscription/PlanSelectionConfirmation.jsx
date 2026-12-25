import { Loader2, X } from "lucide-react";

import { formatDowngradeDate } from "../../../pages/company/planDowngradeState";

function formatPlanName(name) {
  return String(name ?? "Subscription plan")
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

function formatBillingInterval(interval) {
  if (!interval) {
    return "";
  }

  const normalized = String(interval).toLowerCase().replace(/ly$/, "");
  return `per ${normalized}`;
}

function PlanSelectionConfirmation({
  plan,
  currentSubscription,
  upgradeQuote,
  downgradeQuote,
  changeType,
  error,
  submitting,
  submittingText,
  confirmText,
  onCancel,
  onConfirm,
}) {
  if (!plan) {
    return null;
  }

  const isDowngrade = changeType === "downgrade";
  const isUpgrade =
    changeType === "upgrade" ||
    (!changeType && Boolean(currentSubscription));
  const targetPlan = upgradeQuote?.target_plan;
  const downgradeSourcePlan =
    downgradeQuote?.source_plan || currentSubscription;
  const downgradeTargetPlan = downgradeQuote?.target_plan || plan;
  const downgradeEffectiveAt =
    downgradeQuote?.effective_at || currentSubscription?.end_date;

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-sm">
      <section
        aria-labelledby="plan-selection-title"
        aria-modal="true"
        aria-busy={submitting}
        className="w-full max-w-lg rounded-2xl border border-border bg-surface p-6 shadow-2xl sm:p-7"
        role="dialog"
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-primary">
              Confirm plan selection
            </p>
            <h2
              id="plan-selection-title"
              className="mt-1 text-xl font-bold text-text"
            >
              {isDowngrade
                ? `Schedule downgrade to ${formatPlanName(plan.name)}?`
                : isUpgrade
                ? `Upgrade to ${formatPlanName(plan.name)}?`
                : `Select ${formatPlanName(plan.name)}?`}
            </h2>
          </div>
          <button
            type="button"
            onClick={onCancel}
            disabled={submitting}
            aria-label="Close plan selection confirmation"
            className="rounded-lg p-2 text-text-secondary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-50"
          >
            <X aria-hidden="true" size={19} />
          </button>
        </div>

        {isDowngrade ? (
          <div className="mt-5 rounded-xl border border-border bg-background p-4">
            <dl className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-text-secondary">Current plan</dt>
                <dd className="mt-1 font-semibold text-text">
                  {formatPlanName(
                    downgradeSourcePlan?.name ||
                      downgradeSourcePlan?.plan_name
                  )}
                </dd>
                <dd className="text-text-secondary">
                  {formatPrice(
                    downgradeSourcePlan?.price ??
                      downgradeSourcePlan?.plan_price,
                    downgradeSourcePlan?.currency ||
                      downgradeSourcePlan?.plan_currency
                  )}{" "}
                  {formatBillingInterval(
                    downgradeSourcePlan?.billing_interval
                  )}
                </dd>
              </div>
              <div>
                <dt className="text-text-secondary">Target plan</dt>
                <dd className="mt-1 font-semibold text-text">
                  {formatPlanName(downgradeTargetPlan?.name)}
                </dd>
                <dd className="text-text-secondary">
                  {formatPrice(
                    downgradeTargetPlan?.price,
                    downgradeTargetPlan?.currency
                  )}{" "}
                  {formatBillingInterval(
                    downgradeTargetPlan?.billing_interval
                  )}
                </dd>
              </div>
              <div>
                <dt className="text-text-secondary">
                  Scheduled effective date
                </dt>
                <dd className="mt-1 font-semibold text-text">
                  {formatDowngradeDate(downgradeEffectiveAt)}
                </dd>
              </div>
              <div>
                <dt className="text-text-secondary">Payment due now</dt>
                <dd className="mt-1 font-semibold text-text">
                  {formatPrice(
                    downgradeQuote?.payment_amount ??
                      downgradeTargetPlan?.price,
                    downgradeQuote?.payment_currency ??
                      downgradeTargetPlan?.currency
                  )}
                </dd>
              </div>
            </dl>
            <p className="mt-4 text-sm leading-6 text-text-secondary">
              Your current plan will remain active until your current billing
              period ends. After that, your subscription will move to the
              selected plan.
            </p>
            <p className="mt-2 text-xs leading-5 text-text-secondary">
              {downgradeQuote
                ? "Payment is due now and prepays the first target-plan billing period, which begins on the effective date. Your current benefits remain active until then. Once verified and scheduled, the downgrade cannot be cancelled."
                : "Payment is required now and prepays the first target-plan billing period. The next step prepares an order and shows the exact server-provided amount before you confirm payment."}
            </p>
          </div>
        ) : !isUpgrade ? (
          <div className="mt-5 rounded-xl border border-border bg-background p-4">
            <p className="font-semibold text-text">
              {formatPlanName(plan.name)}
            </p>
            <p className="mt-1 text-lg font-bold text-primary">
              {formatPrice(plan.price, plan.currency)}
              <span className="ml-1 text-sm font-medium text-text-secondary">
                {formatBillingInterval(plan.billing_interval)}
              </span>
            </p>
          </div>
        ) : (
          <div className="mt-5 rounded-xl border border-border bg-background p-4">
            {upgradeQuote ? (
              <>
                <dl className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
                  <div>
                    <dt className="text-text-secondary">Current plan</dt>
                    <dd className="mt-1 font-semibold text-text">
                      {formatPlanName(upgradeQuote.source_plan.name)}
                    </dd>
                    <dd className="text-text-secondary">
                      {formatPrice(
                        upgradeQuote.source_plan.price,
                        upgradeQuote.source_plan.currency
                      )}{" "}
                      {formatBillingInterval(
                        upgradeQuote.source_plan.billing_interval
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-text-secondary">Target plan</dt>
                    <dd className="mt-1 font-semibold text-text">
                      {formatPlanName(targetPlan?.name || plan.name)}
                    </dd>
                    <dd className="text-text-secondary">
                      {formatPrice(targetPlan?.price, targetPlan?.currency)}{" "}
                      {formatBillingInterval(targetPlan?.billing_interval)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-text-secondary">
                      Unused value credit
                    </dt>
                    <dd className="mt-1 font-semibold text-text">
                      {formatPrice(
                        upgradeQuote.unused_value_credit,
                        upgradeQuote.currency
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-text-secondary">
                      Upgrade payment
                    </dt>
                    <dd className="mt-1 text-lg font-bold text-primary">
                      {formatPrice(
                        upgradeQuote.upgrade_amount,
                        upgradeQuote.currency
                      )}
                    </dd>
                  </div>
                </dl>
                <p className="mt-3 text-xs leading-5 text-text-secondary">
                  The new billing period starts when the verified upgrade is
                  applied. Existing published jobs and their application data
                  are preserved.
                </p>
                <p className="mt-2 text-xs leading-5 text-text-secondary">
                  New period limits: {targetPlan.active_job_limit} active jobs,{" "}
                  {targetPlan.monthly_publication_limit} publications, and{" "}
                  {targetPlan.monthly_ai_credit_allowance} monthly AI credits.
                  Existing purchased AI credits are retained separately.
                </p>
              </>
            ) : (
              <>
                <p className="text-sm font-semibold text-text">
                  {formatPlanName(currentSubscription.plan_name)} to{" "}
                  {formatPlanName(plan.name)}
                </p>
                <p className="mt-2 text-sm leading-6 text-text-secondary">
                  Continue to calculate your unused-value credit and final
                  payment on the server. Checkout will not open until you
                  review that quote.
                </p>
              </>
            )}
          </div>
        )}

        <p className="mt-4 text-sm leading-6 text-text-secondary">
          {isDowngrade
            ? downgradeQuote
              ? "Confirm to open Razorpay Checkout for the first target-plan period. HireFlow schedules the downgrade only after backend payment verification."
              : "Prepare the payment order to review the exact backend-calculated amount and effective date. No payment is taken until you confirm the next step."
            : isUpgrade
            ? "Your current plan remains active while payment is pending. The upgrade is applied only after the backend verifies a captured payment."
            : "Confirming creates a pending subscription and opens secure checkout. The subscription becomes active only after the backend verifies a captured payment."}
        </p>

        {error && (
          <div
            role="alert"
            className="mt-4 rounded-xl border border-error/20 bg-error/5 px-4 py-3 text-sm leading-6 text-error"
          >
            {error}
          </div>
        )}

        <div className="mt-6 flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
          <button
            type="button"
            onClick={onCancel}
            disabled={submitting}
            className="min-h-11 rounded-xl border border-border px-4 py-2.5 text-sm font-semibold text-text-secondary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={submitting}
            className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-primary px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting && (
              <Loader2
                aria-hidden="true"
                className="animate-spin"
                size={17}
              />
            )}
            {submitting
              ? submittingText || "Preparing checkout..."
              : confirmText ||
                (isDowngrade
                  ? downgradeQuote
                    ? "Pay and schedule downgrade"
                    : "Review payment amount"
                  : isUpgrade && !upgradeQuote
                  ? "Calculate upgrade amount"
                  : "Continue to checkout")}
          </button>
        </div>
      </section>
    </div>
  );
}

export default PlanSelectionConfirmation;
