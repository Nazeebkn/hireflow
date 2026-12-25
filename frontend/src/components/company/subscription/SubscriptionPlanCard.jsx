import {
  BriefcaseBusiness,
  Check,
  FileText,
  Sparkles,
} from "lucide-react";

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

function SubscriptionPlanCard({
  plan,
  isCurrentPlan,
  canSelect,
  actionLabel = "Select Plan",
  onSelect,
}) {
  const isActive = plan.is_active === true;

  return (
    <article className="flex h-full flex-col rounded-2xl border border-border bg-surface p-5 shadow-sm transition-shadow hover:shadow-md sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-xs font-semibold uppercase tracking-wide text-text-secondary">
            Subscription plan
          </p>
          <h3 className="mt-2 truncate text-xl font-bold text-text">
            {formatPlanName(plan.name)}
          </h3>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-2">
          <span
            className={`inline-flex items-center gap-2 rounded-full px-3 py-1 text-xs font-semibold ${
              isActive
                ? "bg-success/10 text-success"
                : "bg-gray-100 text-gray-600"
            }`}
          >
            <span
              aria-hidden="true"
              className={`h-1.5 w-1.5 rounded-full ${
                isActive ? "bg-success" : "bg-gray-400"
              }`}
            />
            {isActive ? "Active" : "Inactive"}
          </span>
          {isCurrentPlan && (
            <span className="rounded-full bg-primary/10 px-3 py-1 text-xs font-semibold text-primary">
              Current plan
            </span>
          )}
        </div>
      </div>

      <div className="mt-6 border-b border-border pb-5">
        <p className="text-sm text-text-secondary">Plan price</p>
        <p className="mt-1 text-3xl font-bold tracking-tight text-text">
          {formatPrice(plan.price, plan.currency)}
        </p>
        <p className="mt-1 text-sm text-text-secondary">
          {formatBillingInterval(plan.billing_interval)}
        </p>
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
              {plan.active_job_limit}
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
              Monthly publications
            </dt>
            <dd className="mt-1 text-sm font-semibold text-text">
              {plan.monthly_publication_limit}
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
              Monthly AI credit allowance
            </dt>
            <dd className="mt-1 text-sm font-semibold text-text">
              {plan.monthly_ai_credit_allowance}
            </dd>
          </div>
        </div>
      </dl>

      {isCurrentPlan ? (
        <div className="mt-auto flex min-h-11 items-center gap-2 pt-6 text-sm font-semibold text-primary">
          <Check aria-hidden="true" size={17} />
          Your current subscription
        </div>
      ) : isActive && canSelect ? (
        <div className="mt-auto pt-6">
          <button
            type="button"
            onClick={() => onSelect(plan)}
            className="inline-flex min-h-11 w-full items-center justify-center rounded-xl bg-primary px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-primary-hover focus:outline-none focus:ring-2 focus:ring-primary/30 focus:ring-offset-2"
          >
            {actionLabel}
          </button>
        </div>
      ) : null}
    </article>
  );
}

export default SubscriptionPlanCard;
