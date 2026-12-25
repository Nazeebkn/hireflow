import { CheckCircle2 } from "lucide-react";

function SubscriptionActionSuccessDialog({ success, onDone }) {
  if (!success) {
    return null;
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 px-4 py-6">
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="subscription-action-success-title"
        aria-describedby="subscription-action-success-message"
        className="w-full max-w-lg rounded-2xl border border-border bg-surface p-6 shadow-xl sm:p-8"
      >
        <div className="flex items-start gap-4">
          <CheckCircle2
            aria-hidden="true"
            className="mt-0.5 shrink-0 text-success"
            size={28}
          />
          <div className="min-w-0">
            <h2
              id="subscription-action-success-title"
              className="text-lg font-bold text-text"
            >
              {success.title}
            </h2>
            <p
              id="subscription-action-success-message"
              className="mt-2 text-sm leading-6 text-text-secondary"
            >
              {success.message}
            </p>
          </div>
        </div>

        <ul className="mt-5 space-y-3">
          {success.details.map((detail) => (
            <li
              key={detail}
              className="flex items-start gap-3 text-sm leading-6 text-text-secondary"
            >
              <CheckCircle2
                aria-hidden="true"
                className="mt-1 shrink-0 text-success"
                size={16}
              />
              <span>{detail}</span>
            </li>
          ))}
        </ul>

        <p className="mt-5 rounded-xl border border-border bg-background px-4 py-3 text-sm">
          <span className="font-semibold text-text">Expiry date:</span>{" "}
          <span className="text-text-secondary">{success.expiryDate}</span>
        </p>

        <div className="mt-6 flex justify-end">
          <button
            type="button"
            autoFocus
            onClick={onDone}
            className="inline-flex min-h-11 items-center justify-center rounded-lg bg-primary px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-primary-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
          >
            Done
          </button>
        </div>
      </section>
    </div>
  );
}

export default SubscriptionActionSuccessDialog;
