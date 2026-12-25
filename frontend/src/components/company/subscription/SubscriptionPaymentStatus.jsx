import {
  AlertCircle,
  CheckCircle2,
  Info,
  RefreshCw,
} from "lucide-react";

function getStatusStyles(type) {
  if (type === "success") {
    return "border-success/20 bg-success/5 text-success";
  }
  if (
    type === "payment_failed" ||
    type === "verification_rejected" ||
    type === "setup_error" ||
    type === "authentication_required" ||
    type === "permission_denied" ||
    type === "manual_review"
  ) {
    return "border-error/20 bg-error/5 text-error";
  }
  return "border-primary/20 bg-primary/5 text-primary";
}

function getStatusIcon(type, props) {
  if (type === "success") {
    return <CheckCircle2 {...props} />;
  }
  if (
    type === "payment_failed" ||
    type === "verification_rejected" ||
    type === "setup_error" ||
    type === "authentication_required" ||
    type === "permission_denied" ||
    type === "manual_review"
  ) {
    return <AlertCircle {...props} />;
  }
  return <Info {...props} />;
}

function SubscriptionPaymentStatus({
  notice,
  attempt,
  busy,
  onRetryCheckout,
  onRetryVerification,
  onReconcilePayment,
  additionalAttempts = [],
  attemptReconcileResults = {},
  attemptReconcileBusyId,
  onReconcileAttempt,
  onReauthenticate,
  onRefreshSubscription,
}) {
  if (!notice) {
    return null;
  }

  const retryAction = {
    retry_checkout: {
      label: "Retry checkout",
      onClick: onRetryCheckout,
    },
    retry_setup: {
      label: "Retry payment setup",
      onClick: onRetryCheckout,
    },
    retry_verification: {
      label: "Retry verification",
      onClick: onRetryVerification,
    },
    reconcile_payment: {
      label: "Check payment status",
      onClick: onReconcilePayment,
    },
    reauthenticate: {
      label: "Sign in again",
      onClick: onReauthenticate,
    },
    refresh_subscription: {
      label: "Refresh subscription",
      onClick: onRefreshSubscription,
    },
  }[notice.action];

  return (
    <section
      role={notice.type === "success" ? "status" : "alert"}
      aria-live={notice.type === "success" ? "polite" : "assertive"}
      className={`rounded-2xl border p-5 shadow-sm ${getStatusStyles(
        notice.type
      )}`}
    >
      <div className="flex items-start gap-3">
        {getStatusIcon(notice.type, {
          "aria-hidden": true,
          className: "mt-0.5 shrink-0",
          size: 20,
        })}
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold">{notice.message}</p>
          {attempt?.subscription && (
            <div className="mt-2 text-sm opacity-90">
              <p>
                {attempt.isUpgrade ? "Upgrade target" : "Selected plan"}:{" "}
                {attempt.plan?.name || "Subscription plan"}.
              </p>
              {attempt.isUpgrade && attempt.upgradeQuote && (
                <p>
                  Upgrade amount: {attempt.upgradeQuote.currency}{" "}
                  {attempt.upgradeQuote.upgrade_amount}.
                </p>
              )}
              <p>
                Subscription selection status:{" "}
                {attempt.subscription.status || "Pending"}.
              </p>
            </div>
          )}
          {additionalAttempts.length > 0 && (
            <div className="mt-4 space-y-3">
              <p className="text-sm font-semibold">
                Unresolved payment attempts
              </p>
              {additionalAttempts.map((paymentAttempt) => {
                const attemptKey = [
                  paymentAttempt.recovery_id || "",
                  paymentAttempt.payment_id,
                  paymentAttempt.razorpay_payment_id ||
                    paymentAttempt.razorpay_order_id ||
                    "",
                ].join(":");
                const attemptResult =
                  attemptReconcileResults[attemptKey];
                const isBusy = attemptReconcileBusyId === attemptKey;
                return (
                  <div
                    key={attemptKey}
                    className="rounded-lg border border-current/20 p-3"
                  >
                    <p className="text-sm">
                      {paymentAttempt.payment_type ===
                      "SUBSCRIPTION_UPGRADE"
                        ? "Plan upgrade"
                        : "Subscription"}{" "}
                      payment #{paymentAttempt.payment_id}:{" "}
                      {paymentAttempt.order_state}.
                    </p>
                    {paymentAttempt.recovery_reason && (
                      <p className="mt-1 text-sm">
                        {paymentAttempt.recovery_reason}
                      </p>
                    )}
                    {(paymentAttempt.razorpay_order_id ||
                      paymentAttempt.razorpay_payment_id) && (
                      <p className="mt-1 break-all text-xs">
                        {paymentAttempt.razorpay_order_id &&
                          `Order: ${paymentAttempt.razorpay_order_id} `}
                        {paymentAttempt.razorpay_payment_id &&
                          `Payment: ${paymentAttempt.razorpay_payment_id}`}
                      </p>
                    )}
                    {attemptResult && (
                      <p className="mt-1 text-sm">{attemptResult.message}</p>
                    )}
                    {onReconcileAttempt && (
                      <button
                        type="button"
                        onClick={() => onReconcileAttempt(paymentAttempt)}
                        disabled={busy || isBusy}
                        className="mt-3 inline-flex min-h-9 items-center justify-center gap-2 rounded-lg border border-current/30 px-3 py-1.5 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-60"
                      >
                        {isBusy ? "Checking..." : "Check this payment"}
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          {retryAction && (
            <button
              type="button"
              onClick={retryAction.onClick}
              disabled={busy}
              className="mt-4 inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-60"
            >
              {busy && (
                <RefreshCw
                  aria-hidden="true"
                  className="animate-spin"
                  size={16}
                />
              )}
              {retryAction.label}
            </button>
          )}
        </div>
      </div>
    </section>
  );
}

export default SubscriptionPaymentStatus;
