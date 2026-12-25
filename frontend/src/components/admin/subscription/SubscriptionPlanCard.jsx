import {
  BriefcaseBusiness,
  FileText,
  Pencil,
  Power,
  Sparkles,
} from "lucide-react";

import SubscriptionPlanStatus from "./SubscriptionPlanStatus";

function formatLabel(value) {
  if (!value) {
    return "Not specified";
  }

  return String(value)
    .toLowerCase()
    .replace(/_/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function SubscriptionPlanCard({ plan, onEdit, onToggleStatus }) {
  const planType = String(plan.name || "").toUpperCase();
  const planTone = {
    STARTER: {
      card: "border-emerald-200 bg-emerald-50/60",
      label: "bg-emerald-100/80 text-emerald-800",
      name: "text-emerald-900",
    },
    GROWTH: {
      card: "border-sky-200 bg-sky-50/60",
      label: "bg-sky-100/80 text-sky-800",
      name: "text-sky-900",
    },
  }[planType];

  return (
    <article className={`flex h-full flex-col rounded-2xl border p-5 shadow-sm transition-shadow hover:shadow-md sm:p-6 ${planTone?.card || "border-border bg-surface"}`}>
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold uppercase tracking-wide ${planTone?.label || "bg-background text-text-secondary"}`}>
            Subscription plan
          </p>
          <h2 className={`mt-2 truncate text-xl font-bold ${planTone?.name || "text-text"}`}>
            {formatLabel(plan.name)}
          </h2>
        </div>
        <SubscriptionPlanStatus isActive={plan.is_active} />
      </div>

      <div className="mt-6 border-b border-border pb-5">
        <p className="text-sm text-text-secondary">Price</p>
        <div className="mt-1 flex flex-wrap items-baseline gap-x-2">
          <span className="text-sm font-semibold text-text-secondary">
            {plan.currency ?? "—"}
          </span>
          <span className="text-3xl font-bold tracking-tight text-text">
            {plan.price ?? "—"}
          </span>
          <span className="text-sm text-text-secondary">
            / {formatLabel(plan.billing_interval).toLowerCase()}
          </span>
        </div>
      </div>

      <dl className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="flex items-start gap-3">
          <BriefcaseBusiness
            aria-hidden="true"
            className="mt-0.5 shrink-0 text-primary"
            size={18}
          />
          <div>
            <dt className="text-xs font-medium text-text-secondary">
              Active job limit
            </dt>
            <dd className="mt-1 text-sm font-semibold text-text">
              {plan.active_job_limit ?? "—"}
            </dd>
          </div>
        </div>

        <div className="flex items-start gap-3">
          <FileText
            aria-hidden="true"
            className="mt-0.5 shrink-0 text-primary"
            size={18}
          />
          <div>
            <dt className="text-xs font-medium text-text-secondary">
              Monthly job publications
            </dt>
            <dd className="mt-1 text-sm font-semibold text-text">
              {plan.monthly_publication_limit ?? "—"}
            </dd>
          </div>
        </div>

        <div className="flex items-start gap-3 sm:col-span-2">
          <Sparkles
            aria-hidden="true"
            className="mt-0.5 shrink-0 text-primary"
            size={18}
          />
          <div>
            <dt className="text-xs font-medium text-text-secondary">
              Monthly AI credits
            </dt>
            <dd className="mt-1 text-sm font-semibold text-text">
              {plan.monthly_ai_credit_allowance ?? "—"}
            </dd>
          </div>
        </div>
      </dl>

      <div className="mt-auto flex flex-wrap gap-2 pt-6">
        <button
          type="button"
          onClick={() => onEdit(plan)}
          aria-label={`Edit ${formatLabel(plan.name)} plan`}
          className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border border-border px-4 py-2 text-sm font-semibold text-primary transition hover:bg-primary/5 focus:outline-none focus:ring-2 focus:ring-primary/30"
        >
          <Pencil aria-hidden="true" size={16} />
          Edit
        </button>
        <button
          type="button"
          onClick={(event) => {
            event.stopPropagation();
            onToggleStatus(plan);
          }}
          aria-label={`${plan.is_active ? "Deactivate" : "Activate"} ${formatLabel(plan.name)} plan`}
          className={`inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border px-4 py-2 text-sm font-semibold transition focus:outline-none focus:ring-2 focus:ring-primary/30 ${
            plan.is_active
              ? "border-error/30 text-error hover:bg-error/5"
              : "border-primary/30 text-primary hover:bg-primary/5"
          }`}
        >
          <Power aria-hidden="true" size={16} />
          {plan.is_active ? "Deactivate" : "Activate"}
        </button>
      </div>
    </article>
  );
}

export default SubscriptionPlanCard;
