import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  CreditCard,
  Loader2,
  Pencil,
  Plus,
  Power,
  RefreshCw,
  Trash2,
} from "lucide-react";

import {
  createAdminAICreditPack,
  deleteAdminAICreditPack,
  getAdminAICreditPacks,
  updateAdminAICreditPack,
  updateAdminAICreditPackStatus,
} from "../../../services/admin/subscriptionService";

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

function getErrorMessage(error, fallback) {
  return (
    collectMessages(error?.response?.data).join(" ") ||
    error?.message ||
    fallback
  );
}

function formatCreatedDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "—"
    : date.toLocaleDateString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
      });
}

function AICreditPackageForm({ pack, saving, onClose, onSave }) {
  const [values, setValues] = useState({
    name: pack?.name ?? "",
    description: pack?.description ?? "",
    credits: pack?.credits == null ? "" : String(pack.credits),
    price: pack?.price == null ? "" : String(pack.price),
    currency: pack?.currency ?? "",
    is_active: pack?.is_active ?? true,
  });
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState("");

  const change = (event) => {
    const { name, value, checked, type } = event.target;
    setValues((current) => ({
      ...current,
      [name]:
        type === "checkbox"
          ? checked
          : name === "currency"
            ? value.toUpperCase()
            : value,
    }));
    setErrors((current) => ({ ...current, [name]: "" }));
    setFormError("");
  };

  const submit = async (event) => {
    event.preventDefault();
    const nextErrors = {};
    const name = values.name.trim();
    const credits = values.credits.trim();
    const price = values.price.trim();
    const currency = values.currency.trim();

    if (!name) {
      nextErrors.name = "Package name is required.";
    } else if (name.length > 100) {
      nextErrors.name = "Package name must be 100 characters or fewer.";
    }
    if (values.description.length > 500) {
      nextErrors.description = "Description must be 500 characters or fewer.";
    }
    if (!/^\d+$/.test(credits) || !Number.isSafeInteger(Number(credits)) || Number(credits) < 1 || Number(credits) > 2147483647) {
      nextErrors.credits = "Enter a whole number from 1 to 2,147,483,647.";
    }
    if (!/^\d+(?:\.\d{1,2})?$/.test(price) || !Number.isFinite(Number(price)) || Number(price) <= 0 || Number(price) > 99999999.99) {
      nextErrors.price = "Enter a positive price with up to 2 decimal places.";
    }
    if (!/^[A-Z]{3}$/.test(currency)) {
      nextErrors.currency = "Enter a 3-letter uppercase currency code.";
    }

    setErrors(nextErrors);
    setFormError("");
    if (Object.keys(nextErrors).length) {
      return;
    }

    try {
      await onSave({
        name,
        description: values.description.trim(),
        credits: Number(credits),
        price,
        currency,
        is_active: values.is_active,
      });
    } catch (error) {
      const details = error?.response?.data;
      if (details && typeof details === "object" && !Array.isArray(details)) {
        const fieldErrors = {};
        Object.entries(details).forEach(([field, detail]) => {
          if (["name", "description", "credits", "price", "currency"].includes(field)) {
            fieldErrors[field] = collectMessages(detail).join(" ");
          }
        });
        setErrors((current) => ({ ...current, ...fieldErrors }));
      }
      setFormError(getErrorMessage(error, "The package could not be saved."));
    }
  };

  const fieldClass = (field) =>
    `w-full rounded-xl border bg-background px-4 py-3 text-sm text-text outline-none focus:ring-2 ${
      errors[field]
        ? "border-error focus:border-error focus:ring-error/20"
        : "border-border focus:border-primary focus:ring-primary/20"
    }`;

  return (
    <div className="fixed inset-0 z-[120] flex items-center justify-center bg-slate-950/50 p-3 backdrop-blur-sm sm:p-6">
      <section
        aria-labelledby="ai-credit-package-form-title"
        aria-modal="true"
        className="max-h-[94vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-border bg-surface shadow-2xl"
        role="dialog"
      >
        <div className="border-b border-border px-5 py-5 sm:px-7">
          <p className="text-xs font-semibold uppercase tracking-wide text-primary">
            AI credit management
          </p>
          <h2 id="ai-credit-package-form-title" className="mt-1 text-xl font-bold text-text">
            {pack ? "Edit AI credit package" : "Create AI credit package"}
          </h2>
        </div>
        <form noValidate onSubmit={submit}>
          <fieldset disabled={saving} className="grid gap-5 px-5 py-6 sm:grid-cols-2 sm:px-7">
            {[
              ["name", "Package name", "text"],
              ["credits", "AI credit amount", "number"],
              ["price", "Price", "number"],
              ["currency", "Currency", "text"],
            ].map(([field, label, type]) => (
              <div key={field} className="space-y-2">
                <label htmlFor={`ai-pack-${field}`} className="block text-sm font-medium text-text">
                  {label}<span className="ml-1 text-error">*</span>
                </label>
                <input
                  id={`ai-pack-${field}`}
                  name={field}
                  type={type}
                  value={values[field]}
                  onChange={change}
                  min={field === "credits" ? "1" : field === "price" ? "0.01" : undefined}
                  max={field === "credits" ? "2147483647" : field === "price" ? "99999999.99" : undefined}
                  step={field === "credits" ? "1" : field === "price" ? "0.01" : undefined}
                  maxLength={field === "name" ? 100 : field === "currency" ? 3 : undefined}
                  aria-invalid={Boolean(errors[field])}
                  aria-describedby={errors[field] ? `ai-pack-${field}-error` : undefined}
                  className={fieldClass(field)}
                  required
                />
                {errors[field] && (
                  <p id={`ai-pack-${field}-error`} className="text-sm text-error">{errors[field]}</p>
                )}
              </div>
            ))}
            <div className="space-y-2 sm:col-span-2">
              <label htmlFor="ai-pack-description" className="block text-sm font-medium text-text">
                Description <span className="text-text-secondary">(optional)</span>
              </label>
              <textarea
                id="ai-pack-description"
                name="description"
                rows={3}
                maxLength={500}
                value={values.description}
                onChange={change}
                aria-invalid={Boolean(errors.description)}
                className={fieldClass("description")}
              />
              {errors.description && <p className="text-sm text-error">{errors.description}</p>}
            </div>
            <label className="flex min-h-[72px] items-center justify-between gap-4 rounded-xl border border-border bg-background px-4 py-3 sm:col-span-2">
              <span>
                <span className="block text-sm font-medium text-text">Active package</span>
                <span className="mt-1 block text-xs text-text-secondary">Available in the company purchase list</span>
              </span>
              <input
                type="checkbox"
                name="is_active"
                checked={values.is_active}
                onChange={change}
                className="h-4 w-4 accent-primary"
              />
            </label>
          </fieldset>
          <div className="border-t border-border px-5 py-5 sm:px-7">
            {formError && (
              <div role="alert" className="mb-4 rounded-xl border border-error/20 bg-error/5 px-4 py-3 text-sm text-error">
                {formError}
              </div>
            )}
            <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
              <button type="button" onClick={onClose} disabled={saving} className="min-h-11 rounded-xl border border-border px-5 py-2.5 text-sm font-semibold text-text-secondary hover:bg-background">
                Cancel
              </button>
              <button type="submit" disabled={saving} className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-primary px-5 py-2.5 text-sm font-semibold text-white hover:bg-primary-hover disabled:opacity-60">
                {saving && <Loader2 aria-hidden="true" size={17} className="animate-spin" />}
                {saving ? "Saving..." : pack ? "Save changes" : "Create package"}
              </button>
            </div>
          </div>
        </form>
      </section>
    </div>
  );
}

function AICreditPackagesManagement() {
  const [packs, setPacks] = useState([]);
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState("");
  const [notice, setNotice] = useState("");
  const [formPack, setFormPack] = useState(undefined);
  const [saving, setSaving] = useState(false);
  const [confirmation, setConfirmation] = useState(null);
  const [actionError, setActionError] = useState("");

  const loadPacks = useCallback(async () => {
    setLoading(true);
    setErrorMessage("");
    try {
      const result = await getAdminAICreditPacks();
      if (!Array.isArray(result)) {
        throw new Error("The AI credit packages response was invalid.");
      }
      setPacks(result);
    } catch (error) {
      console.error("Failed to load AI credit packages:", error);
      setErrorMessage(getErrorMessage(error, "AI credit packages could not be loaded."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    queueMicrotask(() => {
      if (active) {
        void loadPacks();
      }
    });
    return () => {
      active = false;
    };
  }, [loadPacks]);

  const savePack = async (data) => {
    setSaving(true);
    try {
      if (formPack) {
        await updateAdminAICreditPack(formPack.id, data);
        setNotice("AI credit package updated successfully.");
      } else {
        await createAdminAICreditPack(data);
        setNotice("AI credit package created successfully.");
      }
      setFormPack(undefined);
      await loadPacks();
    } finally {
      setSaving(false);
    }
  };

  const confirmAction = async () => {
    if (!confirmation || saving) {
      return;
    }
    const { pack, action } = confirmation;
    setSaving(true);
    setActionError("");
    try {
      if (action === "delete") {
        await deleteAdminAICreditPack(pack.id);
        setNotice("AI credit package deleted.");
      } else {
        await updateAdminAICreditPackStatus(pack.id, !pack.is_active);
        setNotice(`AI credit package ${pack.is_active ? "deactivated" : "activated"}.`);
      }
      setConfirmation(null);
      await loadPacks();
    } catch (error) {
      console.error(`Failed to ${action} AI credit package:`, error);
      setActionError(getErrorMessage(error, "The requested package action failed."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section aria-labelledby="ai-credit-packages-heading" className="rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6">
      <div className="mb-5 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-sm font-semibold text-primary">Admin Portal</p>
          <h2 id="ai-credit-packages-heading" className="mt-1 text-xl font-bold tracking-tight text-text sm:text-2xl">
            AI Credit Packages
          </h2>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-text-secondary">
            Manage the additional credits companies can purchase beyond their monthly allowance.
          </p>
        </div>
        <div className="flex flex-col gap-3 self-start sm:flex-row sm:self-auto">
          <button type="button" onClick={() => { setNotice(""); setFormPack(null); }} className="inline-flex min-h-10 items-center justify-center gap-2 rounded-xl bg-primary px-4 py-2 text-sm font-semibold text-white hover:bg-primary-hover">
            <Plus aria-hidden="true" size={17} /> Create package
          </button>
          <button type="button" onClick={() => void loadPacks()} disabled={loading} className="inline-flex min-h-10 items-center justify-center gap-2 rounded-xl border border-border px-4 py-2 text-sm font-semibold text-primary hover:bg-background disabled:opacity-60">
            <RefreshCw aria-hidden="true" size={16} className={loading ? "animate-spin" : ""} /> Refresh
          </button>
        </div>
      </div>

      {notice && (
        <div role="status" className="mb-4 flex items-center gap-3 rounded-xl border border-success/20 bg-success/5 px-4 py-3 text-sm font-medium text-success">
          <CheckCircle2 aria-hidden="true" size={18} /> {notice}
        </div>
      )}
      {errorMessage ? (
        <div role="alert" className="rounded-xl border border-error/20 bg-error/5 p-5">
          <div className="flex items-start gap-3 text-error">
            <AlertCircle aria-hidden="true" size={20} />
            <div>
              <p className="font-semibold">Packages could not be loaded</p>
              <p className="mt-1 text-sm leading-6">{errorMessage}</p>
              <button type="button" onClick={() => void loadPacks()} className="mt-3 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white">Try again</button>
            </div>
          </div>
        </div>
      ) : loading ? (
        <div aria-live="polite" className="flex min-h-40 flex-col items-center justify-center rounded-xl border border-border">
          <div className="h-8 w-8 animate-spin rounded-full border-4 border-primary/20 border-t-primary" />
          <p className="mt-3 text-sm text-text-secondary">Loading AI credit packages...</p>
        </div>
      ) : packs.length === 0 ? (
        <div className="flex min-h-40 flex-col items-center justify-center rounded-xl border border-border px-5 text-center">
          <CreditCard aria-hidden="true" size={24} className="text-primary" />
          <p className="mt-3 font-semibold text-text">No AI credit packages yet</p>
          <p className="mt-1 text-sm text-text-secondary">Create a package to make it available for company purchases.</p>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border">
          <table className="min-w-[900px] w-full divide-y divide-border text-left text-sm">
            <thead className="bg-background/70 text-xs uppercase tracking-wide text-text-secondary">
              <tr>
                {["Package name", "Credit amount", "Price", "Currency", "Status", "Created date", "Actions"].map((heading) => (
                  <th key={heading} scope="col" className="px-4 py-3 font-semibold">{heading}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {packs.map((pack) => (
                <tr key={pack.id} className="bg-surface">
                  <td className="px-4 py-4">
                    <p className="font-semibold text-text">{pack.name}</p>
                    {pack.description && <p className="mt-1 max-w-xs truncate text-xs text-text-secondary">{pack.description}</p>}
                  </td>
                  <td className="px-4 py-4 font-medium text-text">{Number(pack.credits).toLocaleString()}</td>
                  <td className="px-4 py-4 font-medium text-text">{pack.price}</td>
                  <td className="px-4 py-4 text-text-secondary">{pack.currency}</td>
                  <td className="px-4 py-4">
                    <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${pack.is_active ? "bg-success/10 text-success" : "bg-background text-text-secondary"}`}>
                      {pack.is_active ? "Active" : "Inactive"}
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-4 py-4 text-text-secondary">{formatCreatedDate(pack.created_at)}</td>
                  <td className="px-4 py-4">
                    <div className="flex items-center gap-2">
                      <button type="button" onClick={() => setFormPack(pack)} aria-label={`Edit ${pack.name}`} className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-border px-3 text-xs font-semibold text-primary hover:bg-primary/5">
                        <Pencil aria-hidden="true" size={14} /> Edit
                      </button>
                      <button type="button" onClick={() => { setActionError(""); setConfirmation({ pack, action: "status" }); }} aria-label={`${pack.is_active ? "Deactivate" : "Activate"} ${pack.name}`} className={`inline-flex min-h-9 items-center gap-1.5 rounded-lg border px-3 text-xs font-semibold ${pack.is_active ? "border-error/30 text-error hover:bg-error/5" : "border-primary/30 text-primary hover:bg-primary/5"}`}>
                        <Power aria-hidden="true" size={14} /> {pack.is_active ? "Deactivate" : "Activate"}
                      </button>
                      <button type="button" onClick={() => { setActionError(""); setConfirmation({ pack, action: "delete" }); }} disabled={!pack.can_delete} title={pack.can_delete ? "Delete package" : "Packages with payment history cannot be deleted; deactivate instead."} aria-label={`Delete ${pack.name}`} className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-error/30 px-3 text-xs font-semibold text-error hover:bg-error/5 disabled:cursor-not-allowed disabled:opacity-40">
                        <Trash2 aria-hidden="true" size={14} /> Delete
                      </button>
                    </div>
                    {!pack.can_delete && <p className="mt-1 text-xs text-text-secondary">Payment history prevents deletion.</p>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {formPack !== undefined && (
        <AICreditPackageForm
          key={formPack?.id ?? "new-ai-credit-package"}
          pack={formPack}
          saving={saving}
          onClose={() => setFormPack(undefined)}
          onSave={savePack}
        />
      )}
      {confirmation && (
        <div className="fixed inset-0 z-[130] flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-sm">
          <section aria-labelledby="ai-credit-package-action-title" aria-modal="true" role="dialog" className="w-full max-w-md rounded-2xl border border-border bg-surface p-6 shadow-2xl">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary/10 text-primary"><Power aria-hidden="true" size={21} /></div>
            <h3 id="ai-credit-package-action-title" className="mt-4 text-xl font-bold text-text">
              {confirmation.action === "delete" ? "Delete" : confirmation.pack.is_active ? "Deactivate" : "Activate"} {confirmation.pack.name}?
            </h3>
            <p className="mt-2 text-sm leading-6 text-text-secondary">
              {confirmation.action === "delete"
                ? "This package has no payment history and will be permanently removed."
                : confirmation.pack.is_active
                  ? "Companies will no longer see or purchase this package. Existing purchased credits are unaffected."
                  : "This package will become available in the company purchase list."}
            </p>
            {actionError && <p role="alert" className="mt-4 rounded-xl border border-error/20 bg-error/5 px-4 py-3 text-sm text-error">{actionError}</p>}
            <div className="mt-6 flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
              <button type="button" onClick={() => setConfirmation(null)} disabled={saving} className="min-h-10 rounded-xl border border-border px-4 py-2 text-sm font-semibold text-text-secondary hover:bg-background disabled:opacity-50">Cancel</button>
              <button type="button" onClick={() => void confirmAction()} disabled={saving} className={`inline-flex min-h-10 items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold text-white disabled:opacity-60 ${confirmation.action === "delete" ? "bg-error hover:bg-error/90" : confirmation.pack.is_active ? "bg-error hover:bg-error/90" : "bg-primary hover:bg-primary-hover"}`}>
                {saving && <Loader2 aria-hidden="true" size={16} className="animate-spin" />}
                {saving ? "Saving..." : confirmation.action === "delete" ? "Delete package" : confirmation.pack.is_active ? "Deactivate" : "Activate"}
              </button>
            </div>
          </section>
        </div>
      )}
    </section>
  );
}

export default AICreditPackagesManagement;
