import {
  memo,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  AlertCircle,
  BriefcaseBusiness,
  Building2,
  CalendarDays,
  FileText,
  LoaderCircle,
  Send,
  UserRound,
  X,
} from "lucide-react";
import { toast } from "sonner";

import {
  logOfferDiagnosticTiming,
  createCompanyOfferLetter,
  getCompanyOfferPreview,
  sendCompanyOfferLetter,
  updateCompanyOfferDraft,
} from "../../../services/company/offerLetterService";

const employmentTypes = [
  ["FULL_TIME", "Full time"],
  ["PART_TIME", "Part time"],
  ["CONTRACT", "Contract"],
  ["INTERNSHIP", "Internship"],
  ["FREELANCE", "Freelance"],
];

const fieldClassName =
  "w-full rounded-xl border border-border bg-background px-3 py-2.5 text-sm text-text outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/10";

function getLocalDateValue(daysFromNow = 0) {
  const date = new Date();
  date.setDate(date.getDate() + daysFromNow);
  const offset = date.getTimezoneOffset() * 60000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 10);
}

function getErrorMessage(error) {
  const data = error?.response?.data;
  if (typeof data?.detail === "string") return data.detail;
  if (typeof data?.message === "string") return data.message;

  if (data && typeof data === "object" && !(data instanceof Blob)) {
    const messages = Object.values(data)
      .flatMap((value) => (Array.isArray(value) ? value : [value]))
      .filter((value) => typeof value === "string");
    if (messages.length) return messages.join(" ");
  }

  return error?.message || "Unable to complete the offer letter request.";
}

function validateOffer(form) {
  const errors = {};
  const today = getLocalDateValue();
  const salary = Number(form.salary_ctc);
  const probation = Number(form.probation_period_months);
  const hours = Number(form.working_hours_per_week);

  if (!Number.isFinite(salary) || salary <= 0) {
    errors.salary_ctc = "Enter a salary or CTC greater than zero.";
  }
  if (!/^[A-Z]{3}$/.test(form.salary_currency)) {
    errors.salary_currency = "Enter a 3-letter uppercase currency code.";
  }
  if (!employmentTypes.some(([value]) => value === form.employment_type)) {
    errors.employment_type = "Select an employment type.";
  }
  if (!form.joining_date || form.joining_date < today) {
    errors.joining_date = "Choose a joining date that is today or later.";
  }
  if (!form.work_location.trim()) {
    errors.work_location = "Enter the work location.";
  }
  if (
    !Number.isInteger(probation) ||
    probation < 0 ||
    probation > 120
  ) {
    errors.probation_period_months =
      "Enter a probation period from 0 to 120 months.";
  }
  if (!Number.isFinite(hours) || hours <= 0 || hours > 168) {
    errors.working_hours_per_week =
      "Working hours must be greater than zero and at most 168.";
  }
  if (!form.offer_expiry_date || form.offer_expiry_date <= today) {
    errors.offer_expiry_date = "Choose an expiry date after today.";
  }
  if (!form.terms_and_conditions.trim()) {
    errors.terms_and_conditions = "Enter the offer terms and conditions.";
  }
  if (!form.authorized_signatory_name.trim()) {
    errors.authorized_signatory_name = "Enter the authorized signatory name.";
  }
  if (!form.authorized_signatory_designation.trim()) {
    errors.authorized_signatory_designation =
      "Enter the authorized signatory designation.";
  }

  return errors;
}

const CompanyOfferLetterModal = memo(function CompanyOfferLetterModal({
  interview,
  companyProfile,
  offer = null,
  mode,
  diagnosticRequestId = null,
  onClose,
  onSaved,
}) {
  const [form, setForm] = useState(() => ({
    salary_ctc: offer?.salary_ctc || "",
    salary_currency: offer?.salary_currency || "INR",
    employment_type:
      offer?.employment_type || interview?.employment_type || "",
    joining_date: offer?.joining_date || "",
    work_location:
      offer?.work_location || interview?.job_location || "",
    department: offer?.department || "",
    probation_period_months: String(offer?.probation_period_months ?? 0),
    working_hours_per_week: String(offer?.working_hours_per_week || "40"),
    offer_expiry_date: offer?.offer_expiry_date || "",
    terms_and_conditions: offer?.terms_and_conditions || "",
    authorized_signatory_name:
      offer?.authorized_signatory_name ||
      companyProfile?.contact_person ||
      "",
    authorized_signatory_designation:
      offer?.authorized_signatory_designation || "Authorized Signatory",
    authorized_signatory_email:
      offer?.authorized_signatory_email || "",
  }));
  const [fieldErrors, setFieldErrors] = useState({});
  const [submitError, setSubmitError] = useState("");
  const [saving, setSaving] = useState(false);
  const [sending, setSending] = useState(false);
  const [previewUrl, setPreviewUrl] = useState("");
  const [previewLoading, setPreviewLoading] = useState(
    mode === "preview" || mode === "send",
  );
  const [previewError, setPreviewError] = useState("");
  const [previewAttempt, setPreviewAttempt] = useState(0);
  const operationRef = useRef(false);
  const previewUrlRef = useRef(null);
  const previewUrlCreatedAtRef = useRef(null);

  const isFormMode = mode === "create" || mode === "edit";
  const isSendMode = mode === "send";
  const companyLocation = [
    companyProfile?.city,
    companyProfile?.state,
    companyProfile?.country,
  ]
    .filter(Boolean)
    .join(", ");

  useLayoutEffect(() => {
    if (!diagnosticRequestId) return undefined;

    const startMark = `hireflow-offer-modal-open-start-${diagnosticRequestId}`;
    let firstFrame = null;
    let secondFrame = null;
    const recordVisibleTime = () => {
      if (typeof performance === "undefined") return;
      const starts = performance.getEntriesByName(startMark, "mark");
      if (!starts.length) return;
      const visibleAt = performance.now();
      const durationMs = visibleAt - starts[0].startTime;
      performance.measure("hireflow-offer-click-to-modal-visible", {
        start: starts[0].startTime,
        end: visibleAt,
      });
      performance.clearMarks(startMark);
      logOfferDiagnosticTiming(
        "click_to_modal_visible",
        offer?.id,
        diagnosticRequestId,
        durationMs,
      );
    };

    if (typeof window.requestAnimationFrame !== "function") {
      recordVisibleTime();
      return undefined;
    }

    firstFrame = window.requestAnimationFrame(() => {
      secondFrame = window.requestAnimationFrame(recordVisibleTime);
    });
    return () => {
      if (firstFrame !== null) window.cancelAnimationFrame(firstFrame);
      if (secondFrame !== null) window.cancelAnimationFrame(secondFrame);
    };
  }, [diagnosticRequestId, offer?.id]);

  useEffect(() => {
    if (!["preview", "send"].includes(mode) || !offer?.id) return undefined;

    let active = true;
    setPreviewLoading(true);
    setPreviewError("");
    setPreviewUrl("");

    const loadPreview = async () => {
      try {
        const pdf = await getCompanyOfferPreview(
          offer.id,
          offer.updated_at || "",
          diagnosticRequestId,
        );
        if (!active) return;

        const blobReceivedAt =
          typeof performance === "undefined" ? null : performance.now();
        const nextUrl = URL.createObjectURL(pdf);
        if (blobReceivedAt !== null) {
          const objectUrlCreatedAt = performance.now();
          previewUrlCreatedAtRef.current = objectUrlCreatedAt;
          logOfferDiagnosticTiming(
            "pdf_blob_to_object_url",
            offer.id,
            diagnosticRequestId,
            objectUrlCreatedAt - blobReceivedAt,
          );
        }
        previewUrlRef.current = nextUrl;
        setPreviewUrl(nextUrl);
      } catch (error) {
        if (!active) return;
        const message = getErrorMessage(error);
        setPreviewError(message);
        toast.error(message);
      } finally {
        if (active) setPreviewLoading(false);
      }
    };

    void loadPreview();
    return () => {
      active = false;
      if (previewUrlRef.current) {
        URL.revokeObjectURL(previewUrlRef.current);
        previewUrlRef.current = null;
        previewUrlCreatedAtRef.current = null;
      }
    };
  }, [mode, offer?.id, offer?.updated_at, previewAttempt, diagnosticRequestId]);

  const closeModal = () => {
    if (!saving && !sending) onClose();
  };

  const updateField = (event) => {
    const { name, value } = event.target;
    setForm((previous) => ({
      ...previous,
      [name]:
        name === "salary_currency" ? value.toUpperCase() : value,
    }));
    setFieldErrors((previous) => ({ ...previous, [name]: "" }));
    setSubmitError("");
  };

  const handleSaveDraft = async (event) => {
    event.preventDefault();
    if (operationRef.current) return;

    const validationErrors = validateOffer(form);
    setFieldErrors(validationErrors);
    if (Object.keys(validationErrors).length) return;

    if (!interview?.application_id) {
      setSubmitError("Application details are unavailable. Refresh and retry.");
      return;
    }

    operationRef.current = true;
    setSaving(true);
    setSubmitError("");
    const payload = {
      ...form,
      salary_ctc: form.salary_ctc.trim(),
      work_location: form.work_location.trim(),
      department: form.department.trim(),
      probation_period_months: Number(form.probation_period_months),
      working_hours_per_week: form.working_hours_per_week.trim(),
      terms_and_conditions: form.terms_and_conditions.trim(),
      authorized_signatory_name: form.authorized_signatory_name.trim(),
      authorized_signatory_designation:
        form.authorized_signatory_designation.trim(),
      authorized_signatory_email: form.authorized_signatory_email.trim(),
    };

    try {
      const savedOffer =
        mode === "create"
          ? await createCompanyOfferLetter(
              interview.application_id,
              payload,
            )
          : await updateCompanyOfferDraft(offer.id, payload);
      if (savedOffer?.status !== "DRAFT") {
        throw new Error("The server did not confirm a draft offer.");
      }
      onSaved(savedOffer);
      toast.success(
        mode === "create"
          ? "Offer letter draft created."
          : "Offer letter draft updated.",
      );
    } catch (error) {
      const message = getErrorMessage(error);
      setSubmitError(message);
      toast.error(message);
    } finally {
      operationRef.current = false;
      setSaving(false);
    }
  };

  const handleSendOffer = async () => {
    const sendStartedAt =
      typeof performance === "undefined" ? null : performance.now();
    if (
      operationRef.current ||
      !offer?.id ||
      !previewUrl ||
      previewLoading ||
      previewError
    ) {
      return;
    }

    operationRef.current = true;
    setSending(true);
    setSubmitError("");
    try {
      const response = await sendCompanyOfferLetter(
        offer.id,
        diagnosticRequestId,
        sendStartedAt,
      );
      if (
        !["PENDING", "PREPARING", "SENDING", "FAILED", "UNKNOWN", "DELIVERED"].includes(
          response?.delivery_status,
        )
      ) {
        throw new Error("The server did not confirm that delivery was queued.");
      }
      onSaved(response.offer);
      if (response.delivery_status === "DELIVERED") {
        toast.success("Offer letter sent successfully.");
      } else if (["FAILED", "UNKNOWN"].includes(response.delivery_status)) {
        toast.error(
          response.offer?.delivery_failure_message ||
            "Email delivery needs attention.",
        );
      } else {
        toast.success(
          "Offer email queued. Delivery status will update shortly.",
        );
      }
    } catch (error) {
      const message = getErrorMessage(error);
      setSubmitError(message);
      toast.error(message);
    } finally {
      operationRef.current = false;
      setSending(false);
    }
  };

  const title = {
    create: "Create Offer Letter",
    edit: "Edit Offer Draft",
    preview: "Offer Letter Preview",
    send: "Review and Send Offer",
  }[mode];

  const fieldError = (name) =>
    fieldErrors[name] ? (
      <p className="mt-1 text-xs text-rose-700">{fieldErrors[name]}</p>
    ) : null;

  return (
    <div
      className="fixed inset-0 z-[130] flex items-center justify-center overflow-y-auto bg-slate-950/65 px-3 py-5 backdrop-blur-sm sm:px-5"
      onClick={(event) => {
        if (event.target === event.currentTarget) closeModal();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="company-offer-modal-title"
        className="my-auto max-h-[94vh] w-full max-w-4xl overflow-hidden rounded-2xl border border-border bg-surface shadow-2xl"
      >
        <header className="flex items-start justify-between gap-4 border-b border-border px-5 py-4 sm:px-6">
          <div className="flex min-w-0 items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
              <FileText size={19} />
            </div>
            <div>
              <h2
                id="company-offer-modal-title"
                className="text-lg font-bold text-text sm:text-xl"
              >
                {title}
              </h2>
              <p className="mt-1 text-xs text-text-secondary sm:text-sm">
                {interview?.candidate_name || offer?.candidate_name || "Candidate"}{" "}
                · {interview?.job_title || offer?.job_title || "Position"}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={closeModal}
            disabled={saving || sending}
            aria-label="Close offer letter"
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-text-secondary transition hover:bg-background hover:text-text disabled:opacity-50"
          >
            <X size={19} />
          </button>
        </header>

        <div className="max-h-[calc(94vh-72px)] overflow-y-auto px-4 py-4 sm:px-6 sm:py-5">
          <div className="mb-5 grid gap-3 rounded-xl border border-border bg-background p-4 sm:grid-cols-3">
            <div className="flex items-start gap-2.5">
              <UserRound size={16} className="mt-0.5 shrink-0 text-primary" />
              <div className="min-w-0">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-text-secondary">
                  Candidate
                </p>
                <p className="mt-1 truncate text-sm font-semibold text-text">
                  {interview?.candidate_name || offer?.candidate_name || "Candidate"}
                </p>
              </div>
            </div>
            <div className="flex items-start gap-2.5">
              <BriefcaseBusiness
                size={16}
                className="mt-0.5 shrink-0 text-primary"
              />
              <div className="min-w-0">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-text-secondary">
                  Position
                </p>
                <p className="mt-1 truncate text-sm font-semibold text-text">
                  {interview?.job_title || offer?.job_title || "Position"}
                </p>
                <p className="mt-0.5 truncate text-xs text-text-secondary">
                  {interview?.job_location || offer?.work_location || "Location not set"}
                </p>
              </div>
            </div>
            <div className="flex items-start gap-2.5">
              <Building2 size={16} className="mt-0.5 shrink-0 text-primary" />
              <div className="min-w-0">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-text-secondary">
                  Company
                </p>
                <p className="mt-1 truncate text-sm font-semibold text-text">
                  {companyProfile?.company_name || offer?.company_name || "Company"}
                </p>
                {companyLocation && (
                  <p className="mt-0.5 truncate text-xs text-text-secondary">
                    {companyLocation}
                  </p>
                )}
              </div>
            </div>
          </div>

          {isFormMode ? (
            <form onSubmit={handleSaveDraft} className="space-y-5">
              <div>
                <h3 className="text-sm font-bold text-text">Compensation and role</h3>
                <div className="mt-3 grid gap-4 sm:grid-cols-2">
                  <div>
                    <label htmlFor="offer-salary" className="mb-1.5 block text-sm font-semibold text-text">
                      Salary / CTC
                    </label>
                    <div className="grid grid-cols-[1fr_5.5rem] gap-2">
                      <input
                        id="offer-salary"
                        name="salary_ctc"
                        type="number"
                        min="0.01"
                        step="0.01"
                        required
                        value={form.salary_ctc}
                        onChange={updateField}
                        className={fieldClassName}
                      />
                      <input
                        aria-label="Salary currency"
                        name="salary_currency"
                        value={form.salary_currency}
                        maxLength={3}
                        required
                        onChange={updateField}
                        className={fieldClassName}
                      />
                    </div>
                    {fieldError("salary_ctc") || fieldError("salary_currency")}
                  </div>
                  <div>
                    <label htmlFor="offer-employment-type" className="mb-1.5 block text-sm font-semibold text-text">
                      Employment type
                    </label>
                    <select
                      id="offer-employment-type"
                      name="employment_type"
                      required
                      value={form.employment_type}
                      onChange={updateField}
                      className={fieldClassName}
                    >
                      <option value="">Select type</option>
                      {employmentTypes.map(([value, label]) => (
                        <option key={value} value={value}>{label}</option>
                      ))}
                    </select>
                    {fieldError("employment_type")}
                  </div>
                  <div>
                    <label htmlFor="offer-department" className="mb-1.5 block text-sm font-semibold text-text">
                      Department <span className="font-normal text-text-secondary">(optional)</span>
                    </label>
                    <input
                      id="offer-department"
                      name="department"
                      value={form.department}
                      onChange={updateField}
                      className={fieldClassName}
                    />
                  </div>
                  <div>
                    <label htmlFor="offer-work-location" className="mb-1.5 block text-sm font-semibold text-text">
                      Work location
                    </label>
                    <input
                      id="offer-work-location"
                      name="work_location"
                      required
                      value={form.work_location}
                      onChange={updateField}
                      className={fieldClassName}
                    />
                    {fieldError("work_location")}
                  </div>
                </div>
              </div>

              <div>
                <h3 className="text-sm font-bold text-text">Dates and working terms</h3>
                <div className="mt-3 grid gap-4 sm:grid-cols-2">
                  <div>
                    <label htmlFor="offer-joining-date" className="mb-1.5 block text-sm font-semibold text-text">
                      Joining date
                    </label>
                    <input
                      id="offer-joining-date"
                      name="joining_date"
                      type="date"
                      min={getLocalDateValue()}
                      required
                      value={form.joining_date}
                      onChange={updateField}
                      className={fieldClassName}
                    />
                    {fieldError("joining_date")}
                  </div>
                  <div>
                    <label htmlFor="offer-expiry-date" className="mb-1.5 block text-sm font-semibold text-text">
                      Offer expiry date
                    </label>
                    <input
                      id="offer-expiry-date"
                      name="offer_expiry_date"
                      type="date"
                      min={getLocalDateValue(1)}
                      required
                      value={form.offer_expiry_date}
                      onChange={updateField}
                      className={fieldClassName}
                    />
                    {fieldError("offer_expiry_date")}
                  </div>
                  <div>
                    <label htmlFor="offer-probation" className="mb-1.5 block text-sm font-semibold text-text">
                      Probation period (months)
                    </label>
                    <input
                      id="offer-probation"
                      name="probation_period_months"
                      type="number"
                      min="0"
                      max="120"
                      step="1"
                      required
                      value={form.probation_period_months}
                      onChange={updateField}
                      className={fieldClassName}
                    />
                    {fieldError("probation_period_months")}
                  </div>
                  <div>
                    <label htmlFor="offer-working-hours" className="mb-1.5 block text-sm font-semibold text-text">
                      Working hours per week
                    </label>
                    <input
                      id="offer-working-hours"
                      name="working_hours_per_week"
                      type="number"
                      min="0.01"
                      max="168"
                      step="0.01"
                      required
                      value={form.working_hours_per_week}
                      onChange={updateField}
                      className={fieldClassName}
                    />
                    {fieldError("working_hours_per_week")}
                  </div>
                </div>
              </div>

              <div>
                <label htmlFor="offer-terms" className="mb-1.5 block text-sm font-semibold text-text">
                  Terms and conditions
                </label>
                <textarea
                  id="offer-terms"
                  name="terms_and_conditions"
                  rows={5}
                  required
                  value={form.terms_and_conditions}
                  onChange={updateField}
                  placeholder="Enter the terms and conditions included in this offer."
                  className={`${fieldClassName} resize-y`}
                />
                {fieldError("terms_and_conditions")}
              </div>

              <div>
                <h3 className="text-sm font-bold text-text">Authorized signatory</h3>
                <div className="mt-3 grid gap-4 sm:grid-cols-2">
                  <div>
                    <label htmlFor="offer-signatory-name" className="mb-1.5 block text-sm font-semibold text-text">
                      Name
                    </label>
                    <input
                      id="offer-signatory-name"
                      name="authorized_signatory_name"
                      required
                      value={form.authorized_signatory_name}
                      onChange={updateField}
                      className={fieldClassName}
                    />
                    {fieldError("authorized_signatory_name")}
                  </div>
                  <div>
                    <label htmlFor="offer-signatory-designation" className="mb-1.5 block text-sm font-semibold text-text">
                      Designation
                    </label>
                    <input
                      id="offer-signatory-designation"
                      name="authorized_signatory_designation"
                      required
                      value={form.authorized_signatory_designation}
                      onChange={updateField}
                      className={fieldClassName}
                    />
                    {fieldError("authorized_signatory_designation")}
                  </div>
                  <div className="sm:col-span-2">
                    <label htmlFor="offer-signatory-email" className="mb-1.5 block text-sm font-semibold text-text">
                      Email <span className="font-normal text-text-secondary">(optional)</span>
                    </label>
                    <input
                      id="offer-signatory-email"
                      name="authorized_signatory_email"
                      type="email"
                      value={form.authorized_signatory_email}
                      onChange={updateField}
                      className={fieldClassName}
                    />
                  </div>
                </div>
              </div>

              {submitError && (
                <div role="alert" className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-700">
                  <AlertCircle size={17} className="mt-0.5 shrink-0" />
                  <span>{submitError}</span>
                </div>
              )}

              <footer className="flex flex-col-reverse gap-3 border-t border-border pt-4 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  onClick={closeModal}
                  disabled={saving}
                  className="rounded-xl border border-border px-4 py-2.5 text-sm font-semibold text-text transition hover:bg-background disabled:opacity-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="inline-flex items-center justify-center gap-2 rounded-xl bg-primary px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {saving && <LoaderCircle size={16} className="animate-spin" />}
                  {saving ? "Saving draft..." : "Save as Draft"}
                </button>
              </footer>
            </form>
          ) : (
            <div className="space-y-4">
              {isSendMode && (
                <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-3 text-sm text-amber-900">
                  <CalendarDays size={17} className="mt-0.5 shrink-0" />
                  <p>
                    Review the generated offer below. Confirming sends this PDF
                    to <strong>{offer?.candidate_email || "the candidate's registered email"}</strong>.
                  </p>
                </div>
              )}

              {previewLoading ? (
                <div className="flex min-h-[45vh] flex-col items-center justify-center gap-3 rounded-xl border border-border bg-background text-sm text-text-secondary">
                  <LoaderCircle size={24} className="animate-spin text-primary" />
                  Generating the latest offer preview...
                </div>
              ) : previewError ? (
                <div role="alert" className="flex min-h-48 flex-col items-center justify-center gap-3 rounded-xl border border-rose-200 bg-rose-50 p-5 text-center text-sm text-rose-700">
                  <AlertCircle size={22} />
                  <p>{previewError}</p>
                  <button
                    type="button"
                    onClick={() => {
                      setPreviewLoading(true);
                      setPreviewError("");
                      setPreviewUrl("");
                      setPreviewAttempt((attempt) => attempt + 1);
                    }}
                    className="rounded-lg border border-rose-300 px-3 py-2 font-semibold transition hover:bg-rose-100"
                  >
                    Retry preview
                  </button>
                </div>
              ) : previewUrl ? (
                <iframe
                  title="Generated offer letter PDF preview"
                  src={previewUrl}
                  onLoad={() => {
                    if (previewUrlCreatedAtRef.current !== null) {
                      const durationMs =
                        performance.now() - previewUrlCreatedAtRef.current;
                      performance.measure("hireflow-offer-pdf-iframe-load", {
                        start: previewUrlCreatedAtRef.current,
                        end: performance.now(),
                      });
                      logOfferDiagnosticTiming(
                        "object_url_to_iframe_load",
                        offer?.id,
                        diagnosticRequestId,
                        durationMs,
                      );
                      previewUrlCreatedAtRef.current = null;
                    }
                  }}
                  className="h-[55vh] min-h-80 w-full rounded-xl border border-border bg-white sm:h-[65vh]"
                />
              ) : (
                <div className="flex min-h-48 items-center justify-center rounded-xl border border-border bg-background text-sm text-text-secondary">
                  Preparing preview...
                </div>
              )}

              {submitError && (
                <div role="alert" className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-700">
                  <AlertCircle size={17} className="mt-0.5 shrink-0" />
                  <span>{submitError}</span>
                </div>
              )}

              <footer className="flex flex-col-reverse gap-3 border-t border-border pt-4 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  onClick={closeModal}
                  disabled={sending}
                  className="rounded-xl border border-border px-4 py-2.5 text-sm font-semibold text-text transition hover:bg-background disabled:opacity-50"
                >
                  {isSendMode ? "Cancel" : "Close"}
                </button>
                {isSendMode && (
                  <button
                    type="button"
                    onClick={handleSendOffer}
                    disabled={
                      sending ||
                      previewLoading ||
                      !previewUrl ||
                      Boolean(previewError)
                    }
                    className="inline-flex items-center justify-center gap-2 rounded-xl bg-emerald-600 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {sending ? (
                      <LoaderCircle size={16} className="animate-spin" />
                    ) : (
                      <Send size={16} />
                    )}
                    {sending ? "Sending offer..." : "Confirm and Send Offer"}
                  </button>
                )}
              </footer>
            </div>
          )}
        </div>
      </section>
    </div>
  );
});

export default CompanyOfferLetterModal;
