import { Loader2, Power } from "lucide-react";

function formatPlanName(name) {
  return String(name)
    .toLowerCase()
    .replace(/_/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function SubscriptionPlanStatusConfirmation({
  plan,
  errorMessage,
  saving,
  onCancel,
  onConfirm,
}) {
  const willActivate = !plan.is_active;
  const action = willActivate ? "Activate" : "Deactivate";
  const planName = formatPlanName(plan.name);

  return (
    <div className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-sm">
      <section
        aria-labelledby="plan-status-confirmation-title"
        aria-modal="true"
        aria-busy={saving}
        className="w-full max-w-md rounded-2xl border border-border bg-surface p-6 shadow-2xl sm:p-7"
        role="dialog"
      >
        <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary/10 text-primary">
          <Power aria-hidden="true" size={21} />
        </div>
        <h2
          id="plan-status-confirmation-title"
          className="mt-4 text-xl font-bold text-text"
        >
          {action} {planName} plan?
        </h2>
        <p className="mt-2 text-sm leading-6 text-text-secondary">
          {willActivate
            ? "This will mark the plan as active again."
            : "This will mark the plan as inactive. The plan will not be deleted and can be activated again."}
        </p>

        {errorMessage && (
          <div
            role="alert"
            className="mt-4 rounded-xl border border-error/20 bg-error/5 px-4 py-3 text-sm leading-6 text-error"
          >
            {errorMessage}
          </div>
        )}

        <div className="mt-6 flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
          <button
            type="button"
            onClick={onCancel}
            disabled={saving}
            className="min-h-11 rounded-xl border border-border px-4 py-2.5 text-sm font-semibold text-text-secondary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={saving}
            className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold text-white transition disabled:cursor-not-allowed disabled:opacity-60 ${
              willActivate
                ? "bg-primary hover:bg-primary-hover"
                : "bg-error hover:bg-error/90"
            }`}
          >
            {saving ? (
              <>
                <Loader2
                  aria-hidden="true"
                  className="animate-spin"
                  size={17}
                />
                {willActivate ? "Activating..." : "Deactivating..."}
              </>
            ) : (
              `${action} plan`
            )}
          </button>
        </div>
      </section>
    </div>
  );
}

export default SubscriptionPlanStatusConfirmation;
