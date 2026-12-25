import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Plus,
  CreditCard,
  RefreshCw,
} from "lucide-react";

import AdminPageShell from "../../components/admin/dashboard/AdminPageShell";
import SubscriptionPlanCard from "../../components/admin/subscription/SubscriptionPlanCard";
import CreateSubscriptionPlanForm from "../../components/admin/subscription/CreateSubscriptionPlanForm";
import SubscriptionPlanStatusConfirmation from "../../components/admin/subscription/SubscriptionPlanStatusConfirmation";
import {
  getSubscriptionPlans,
  updateSubscriptionPlanStatus,
} from "../../services/admin/subscriptionService";
import AICreditPackagesManagement from "../../components/admin/subscription/AICreditPackagesManagement";

function getErrorMessage(error) {
  const detail = error?.response?.data?.detail;
  if (typeof detail === "string") {
    return detail;
  }

  return "Subscription plans could not be loaded. Please try again.";
}

function collectErrorMessages(value) {
  if (typeof value === "string") {
    return [value];
  }
  if (Array.isArray(value)) {
    return value.flatMap(collectErrorMessages);
  }
  if (value && typeof value === "object") {
    return Object.values(value).flatMap(collectErrorMessages);
  }
  return [];
}

function getStatusChangeErrorMessage(error) {
  const messages = collectErrorMessages(error?.response?.data);
  return (
    messages.join(" ") ||
    "The plan status could not be changed. Please try again."
  );
}

function SubscriptionPlans() {
  const [plans, setPlans] = useState([]);
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState("");
  const [planForm, setPlanForm] = useState(null);
  const [successMessage, setSuccessMessage] = useState("");
  const [statusChange, setStatusChange] = useState(null);
  const [statusChangeSaving, setStatusChangeSaving] = useState(false);

  const loadPlans = useCallback(async () => {
    setLoading(true);
    setErrorMessage("");

    try {
      const data = await getSubscriptionPlans();
      if (!Array.isArray(data)) {
        throw new Error("The subscription plans response was invalid.");
      }

      setPlans(data);
    } catch (error) {
      console.error("Failed to load subscription plans:", error);
      setErrorMessage(getErrorMessage(error));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadPlans();
  }, [loadPlans]);

  const handlePlanSaved = useCallback(async (mode) => {
    setPlanForm(null);
    setSuccessMessage(
      mode === "edit"
        ? "Subscription plan updated successfully."
        : "Subscription plan created successfully."
    );
    await loadPlans();
  }, [loadPlans]);

  const handleEditPlan = useCallback((plan) => {
    setSuccessMessage("");
    setPlanForm({ mode: "edit", plan });
  }, []);

  const handleRequestStatusChange = useCallback((plan) => {
    setSuccessMessage("");
    setStatusChange({ plan, errorMessage: "" });
  }, []);

  const handleConfirmStatusChange = useCallback(async () => {
    if (!statusChange || statusChangeSaving) {
      return;
    }

    const { plan } = statusChange;
    const nextIsActive = !plan.is_active;
    setStatusChangeSaving(true);

    try {
      await updateSubscriptionPlanStatus(plan.id, nextIsActive);
      setStatusChange(null);
      setSuccessMessage(
        `Subscription plan ${nextIsActive ? "activated" : "deactivated"} successfully.`
      );
      await loadPlans();
    } catch (error) {
      console.error("Failed to update subscription plan status:", error);
      setStatusChange((current) =>
        current
          ? {
              ...current,
              errorMessage: getStatusChangeErrorMessage(error),
            }
          : current
      );
    } finally {
      setStatusChangeSaving(false);
    }
  }, [loadPlans, statusChange, statusChangeSaving]);

  return (
    <AdminPageShell>
      <div className="mx-auto max-w-7xl">
        <div className="mb-7 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="text-sm font-semibold text-primary">
              Admin Portal
            </p>
            <h1 className="mt-2 text-2xl font-bold tracking-tight text-text sm:text-3xl">
              Subscription Plans
            </h1>
            <p className="mt-2 max-w-2xl text-sm leading-6 text-text-secondary">
              Review plan pricing, billing intervals, usage limits, and
              availability.
            </p>
          </div>

          <div className="flex flex-col gap-3 self-start sm:flex-row sm:self-auto">
            <button
              type="button"
              onClick={() => {
                setSuccessMessage("");
                setPlanForm({ mode: "create", plan: null });
              }}
              className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-primary px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-primary-hover"
            >
              <Plus aria-hidden="true" size={17} />
              Create Plan
            </button>
            <button
              type="button"
              onClick={loadPlans}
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

        {successMessage && (
          <div
            role="status"
            className="mb-5 flex items-center gap-3 rounded-xl border border-success/20 bg-success/5 px-4 py-3 text-sm font-medium text-success"
          >
            <CheckCircle2 aria-hidden="true" size={19} />
            {successMessage}
          </div>
        )}

        {loading ? (
          <div
            aria-live="polite"
            className="flex min-h-64 flex-col items-center justify-center rounded-2xl border border-border bg-surface px-6 text-center shadow-sm"
          >
            <div className="h-9 w-9 animate-spin rounded-full border-4 border-primary/20 border-t-primary" />
            <p className="mt-4 text-sm font-medium text-text-secondary">
              Loading subscription plans...
            </p>
          </div>
        ) : errorMessage ? (
          <div
            role="alert"
            className="rounded-2xl border border-error/20 bg-surface p-6 shadow-sm sm:p-8"
          >
            <div className="flex flex-col items-start gap-4 sm:flex-row">
              <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-error/10 text-error">
                <AlertCircle aria-hidden="true" size={22} />
              </span>
              <div>
                <h2 className="text-base font-semibold text-text">
                  Plans could not be loaded
                </h2>
                <p className="mt-1 text-sm leading-6 text-text-secondary">
                  {errorMessage}
                </p>
                <button
                  type="button"
                  onClick={loadPlans}
                  className="mt-4 inline-flex min-h-10 items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition hover:bg-primary-hover"
                >
                  Try again
                </button>
              </div>
            </div>
          </div>
        ) : plans.length === 0 ? (
          <div className="flex min-h-64 flex-col items-center justify-center rounded-2xl border border-border bg-surface px-6 text-center shadow-sm">
            <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary">
              <CreditCard aria-hidden="true" size={24} />
            </span>
            <h2 className="mt-4 text-base font-semibold text-text">
              No subscription plans found
            </h2>
            <p className="mt-1 max-w-md text-sm leading-6 text-text-secondary">
              Plans will appear here when they are available.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-3">
            {plans.map((plan) => (
              <SubscriptionPlanCard
                key={plan.id}
                plan={plan}
                onEdit={handleEditPlan}
                onToggleStatus={handleRequestStatusChange}
              />
            ))}
          </div>
        )}
        <div className="mt-8">
          <AICreditPackagesManagement />
        </div>
        {/* Payment history is available under Subscription > History. */}
      </div>
      {planForm && (
        <CreateSubscriptionPlanForm
          key={
            planForm.mode === "edit"
              ? `edit-${planForm.plan.id}`
              : "create"
          }
          plan={planForm.plan}
          onClose={() => setPlanForm(null)}
          onSaved={() => handlePlanSaved(planForm.mode)}
        />
      )}
      {statusChange && (
        <SubscriptionPlanStatusConfirmation
          plan={statusChange.plan}
          errorMessage={statusChange.errorMessage}
          saving={statusChangeSaving}
          onCancel={() => setStatusChange(null)}
          onConfirm={handleConfirmStatusChange}
        />
      )}
    </AdminPageShell>
  );
}

export default SubscriptionPlans;
