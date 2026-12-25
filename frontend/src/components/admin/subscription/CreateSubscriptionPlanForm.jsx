import { useState } from "react";
import { Loader2, X } from "lucide-react";

import SelectInput from "../../common/SelectInput";
import {
  createSubscriptionPlan,
  updateSubscriptionPlan,
} from "../../../services/admin/subscriptionService";

const PLAN_NAME_OPTIONS = [
  { value: "STARTER", label: "Starter" },
  { value: "GROWTH", label: "Growth" },
  { value: "BUSINESS", label: "Business" },
];

const BILLING_INTERVAL_OPTIONS = [
  { value: "MONTHLY", label: "Monthly" },
  { value: "YEARLY", label: "Yearly" },
];

const INTEGER_FIELDS = [
  "active_job_limit",
  "monthly_publication_limit",
  "monthly_ai_credit_allowance",
];

function collectMessages(value) {
  if (typeof value === "string") {
    return [value];
  }

  if (Array.isArray(value)) {
    return value.flatMap(collectMessages);
  }

  if (value && typeof value === "object") {
    return Object.values(value).flatMap(collectMessages);
  }

  return [];
}

function parseBackendErrors(error, operation) {
  const responseData = error?.response?.data;
  const fieldErrors = {};
  const generalMessages = [];
  const fieldNames = new Set([
    "name",
    "price",
    "currency",
    "billing_interval",
    ...INTEGER_FIELDS,
  ]);

  if (responseData && typeof responseData === "object" && !Array.isArray(responseData)) {
    Object.entries(responseData).forEach(([field, value]) => {
      const messages = collectMessages(value);
      if (fieldNames.has(field)) {
        fieldErrors[field] = messages.join(" ");
      } else {
        generalMessages.push(...messages);
      }
    });
  } else {
    generalMessages.push(...collectMessages(responseData));
  }

  return {
    fieldErrors,
    generalError:
      generalMessages.join(" ") ||
      `The plan could not be ${
        operation === "update" ? "updated" : "created"
      }. Please review the form and try again.`,
  };
}

function validateForm(formData) {
  const errors = {};

  if (!formData.name) {
    errors.name = "Select a plan name.";
  }

  if (!formData.billing_interval) {
    errors.billing_interval = "Select a billing interval.";
  }

  if (!formData.currency.trim()) {
    errors.currency = "Currency is required.";
  } else if (formData.currency.trim().length > 3) {
    errors.currency = "Currency must be no more than 3 characters.";
  }

  const price = formData.price.trim();
  if (!price) {
    errors.price = "Price is required.";
  } else if (!/^\d+(?:\.\d{1,2})?$/.test(price)) {
    errors.price = "Enter a non-negative amount with up to 2 decimal places.";
  } else if (
    !Number.isFinite(Number(price)) ||
    Number(price) > 99999999.99
  ) {
    errors.price = "Price must not exceed 99,999,999.99.";
  }

  const integerRules = [
    {
      field: "active_job_limit",
      label: "Active job limit",
      minimum: 1,
    },
    {
      field: "monthly_publication_limit",
      label: "Monthly publication limit",
      minimum: 1,
    },
    {
      field: "monthly_ai_credit_allowance",
      label: "Monthly AI credit allowance",
      minimum: 0,
    },
  ];

  integerRules.forEach(({ field, label, minimum }) => {
    const value = formData[field].trim();
    if (!value) {
      errors[field] = `${label} is required.`;
      return;
    }

    const numericValue = Number(value);
    if (
      !/^\d+$/.test(value) ||
      !Number.isSafeInteger(numericValue) ||
      numericValue < minimum ||
      numericValue > 2147483647
    ) {
      errors[field] =
        minimum === 0
          ? `${label} must be a whole number from 0 to 2,147,483,647.`
          : `${label} must be a whole number from 1 to 2,147,483,647.`;
    }
  });

  return errors;
}

function PlanFormField({
  name,
  label,
  value,
  onChange,
  error,
  ...inputProps
}) {
  const errorId = `${name}-error`;

  return (
    <div className="space-y-2">
      <label
        htmlFor={name}
        className="block text-sm font-medium text-text-primary"
      >
        {label}
        <span className="ml-1 text-error">*</span>
      </label>
      <input
        id={name}
        name={name}
        value={value}
        onChange={onChange}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? errorId : undefined}
        className={`w-full rounded-xl border bg-background px-4 py-3 text-sm text-text outline-none transition focus:ring-2 disabled:cursor-not-allowed disabled:opacity-60 ${
          error
            ? "border-error focus:border-error focus:ring-error/20"
            : "border-border focus:border-primary focus:ring-primary/20"
        }`}
        {...inputProps}
      />
      {error && (
        <p id={errorId} className="text-sm text-error">
          {error}
        </p>
      )}
    </div>
  );
}

function CreateSubscriptionPlanForm({ plan = null, onClose, onSaved }) {
  const isEditing = plan !== null;
  const selectedPlanName =
    PLAN_NAME_OPTIONS.find((option) => option.value === plan?.name)?.label ??
    plan?.name;
  const [formData, setFormData] = useState({
    name: plan?.name ?? "",
    price: plan?.price == null ? "" : String(plan.price),
    currency: plan?.currency ?? "INR",
    billing_interval: plan?.billing_interval ?? "MONTHLY",
    active_job_limit:
      plan?.active_job_limit == null ? "" : String(plan.active_job_limit),
    monthly_publication_limit:
      plan?.monthly_publication_limit == null
        ? ""
        : String(plan.monthly_publication_limit),
    monthly_ai_credit_allowance:
      plan?.monthly_ai_credit_allowance == null
        ? ""
        : String(plan.monthly_ai_credit_allowance),
    is_active: plan?.is_active ?? true,
  });
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [saving, setSaving] = useState(false);

  const handleChange = (event) => {
    const { name, type, value, checked } = event.target;
    setFormData((previous) => ({
      ...previous,
      [name]: type === "checkbox" ? checked : value,
    }));
    setFieldErrors((previous) => ({
      ...previous,
      [name]: "",
    }));
    setFormError("");
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (saving) {
      return;
    }

    const validationErrors = validateForm(formData);
    setFieldErrors(validationErrors);
    setFormError("");
    if (Object.keys(validationErrors).length > 0) {
      return;
    }

    const planData = {
      name: formData.name,
      price: formData.price.trim(),
      currency: formData.currency.trim(),
      billing_interval: formData.billing_interval,
      active_job_limit: Number(formData.active_job_limit),
      monthly_publication_limit: Number(
        formData.monthly_publication_limit
      ),
      monthly_ai_credit_allowance: Number(
        formData.monthly_ai_credit_allowance
      ),
      is_active: formData.is_active,
    };

    setSaving(true);
    try {
      if (isEditing) {
        await updateSubscriptionPlan(plan.id, planData);
      } else {
        await createSubscriptionPlan(planData);
      }
      await onSaved();
    } catch (error) {
      const operation = isEditing ? "update" : "create";
      console.error(`Failed to ${operation} subscription plan:`, error);
      const parsedErrors = parseBackendErrors(error, operation);
      setFieldErrors(parsedErrors.fieldErrors);
      setFormError(parsedErrors.generalError);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-950/50 p-3 backdrop-blur-sm sm:p-6">
      <section
        aria-labelledby="create-subscription-plan-title"
        aria-modal="true"
        className="max-h-[94vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-border bg-surface shadow-2xl"
        role="dialog"
      >
        <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-5 sm:px-7">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-primary">
              Subscription management
            </p>
            <h2
              id="create-subscription-plan-title"
              className="mt-1 text-xl font-bold text-text sm:text-2xl"
            >
              {isEditing
                ? `Edit ${selectedPlanName} plan`
                : "Create subscription plan"}
            </h2>
            <p className="mt-2 text-sm leading-6 text-text-secondary">
              {isEditing
                ? "Update the plan details, billing terms, and usage limits."
                : "Set the plan name, billing terms, and usage limits."}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            aria-label="Close subscription plan form"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-text-secondary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-50"
          >
            <X aria-hidden="true" size={19} />
          </button>
        </div>

        <form noValidate onSubmit={handleSubmit}>
          <fieldset
            disabled={saving}
            className="grid grid-cols-1 gap-5 px-5 py-6 sm:grid-cols-2 sm:px-7"
          >
            <SelectInput
              label="Plan name"
              name="name"
              value={formData.name}
              onChange={handleChange}
              options={PLAN_NAME_OPTIONS}
              error={fieldErrors.name}
              required
            />
            <SelectInput
              label="Billing interval"
              name="billing_interval"
              value={formData.billing_interval}
              onChange={handleChange}
              options={BILLING_INTERVAL_OPTIONS}
              error={fieldErrors.billing_interval}
              required
            />
            <PlanFormField
              name="price"
              label="Price"
              type="number"
              min="0"
              max="99999999.99"
              step="0.01"
              inputMode="decimal"
              placeholder="0.00"
              value={formData.price}
              onChange={handleChange}
              error={fieldErrors.price}
              required
            />
            <PlanFormField
              name="currency"
              label="Currency"
              type="text"
              maxLength={3}
              placeholder="INR"
              value={formData.currency}
              onChange={handleChange}
              error={fieldErrors.currency}
              required
            />
            <PlanFormField
              name="active_job_limit"
              label="Active job limit"
              type="number"
              min="1"
              max="2147483647"
              step="1"
              inputMode="numeric"
              placeholder="1"
              value={formData.active_job_limit}
              onChange={handleChange}
              error={fieldErrors.active_job_limit}
              required
            />
            <PlanFormField
              name="monthly_publication_limit"
              label="Monthly publication limit"
              type="number"
              min="1"
              max="2147483647"
              step="1"
              inputMode="numeric"
              placeholder="1"
              value={formData.monthly_publication_limit}
              onChange={handleChange}
              error={fieldErrors.monthly_publication_limit}
              required
            />
            <PlanFormField
              name="monthly_ai_credit_allowance"
              label="Monthly AI credit allowance"
              type="number"
              min="0"
              max="2147483647"
              step="1"
              inputMode="numeric"
              placeholder="0"
              value={formData.monthly_ai_credit_allowance}
              onChange={handleChange}
              error={fieldErrors.monthly_ai_credit_allowance}
              required
            />
            <label className="flex min-h-[72px] items-center justify-between gap-4 rounded-xl border border-border bg-background px-4 py-3 sm:self-end">
              <span>
                <span className="block text-sm font-medium text-text">
                  Active plan
                </span>
                <span className="mt-1 block text-xs text-text-secondary">
                  Available in the company plan list
                </span>
              </span>
              <input
                type="checkbox"
                name="is_active"
                checked={formData.is_active}
                onChange={handleChange}
                className="h-4 w-4 accent-primary"
              />
            </label>
          </fieldset>

          <div className="border-t border-border px-5 py-5 sm:px-7">
            {formError && (
              <div
                role="alert"
                className="mb-4 rounded-xl border border-error/20 bg-error/5 px-4 py-3 text-sm leading-6 text-error"
              >
                {formError}
              </div>
            )}

            <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
              <button
                type="button"
                onClick={onClose}
                disabled={saving}
                className="min-h-11 rounded-xl border border-border px-5 py-2.5 text-sm font-semibold text-text-secondary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-primary px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-60"
              >
                {saving ? (
                  <>
                    <Loader2
                      aria-hidden="true"
                      className="animate-spin"
                      size={17}
                    />
                    {isEditing ? "Saving..." : "Creating..."}
                  </>
                ) : (
                  isEditing ? "Save Changes" : "Create plan"
                )}
              </button>
            </div>
          </div>
        </form>
      </section>
    </div>
  );
}

export default CreateSubscriptionPlanForm;
