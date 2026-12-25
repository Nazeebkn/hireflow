import { useRef, useState } from "react";
import { AlertCircle, XCircle } from "lucide-react";

import { toast } from "sonner";

import { submitCompanyHRInterviewReport } from "../../../services/company/hrInterviewService";

const allowedReportText = /^[A-Za-z0-9 .,!?'"():;/-]+$/;

function validateReport(report) {
  const errors = {};

  if (!report.result) {
    errors.result = "Select an interview result.";
  } else if (!["HIRED", "REJECTED"].includes(report.result)) {
    errors.result = "Select a valid interview result.";
  }

  for (const [field, label] of [
    ["technical_skills_rating", "Technical skills"],
    ["communication_rating", "Communication"],
    ["problem_solving_rating", "Problem solving"],
  ]) {
    const rating = Number(report[field]);
    if (!report[field] || !Number.isInteger(rating) || rating < 1 || rating > 10) {
      errors[field] = `${label} rating must be a whole number from 1 to 10.`;
    }
  }

  const feedback = report.feedback.trim();
  if (feedback.length < 10) {
    errors.feedback = "Feedback must be at least 10 characters.";
  } else if (feedback.length > 3000) {
    errors.feedback = "Feedback cannot exceed 3000 characters.";
  } else if (!allowedReportText.test(feedback)) {
    errors.feedback =
      "Use English letters, numbers, spaces, and standard punctuation only.";
  } else if (!/[A-Za-z]/.test(feedback)) {
    errors.feedback = "Feedback must contain meaningful text.";
  }

  for (const [field, label] of [
    ["strengths", "Strengths"],
    ["areas_for_improvement", "Areas for improvement"],
  ]) {
    const value = report[field].trim();
    if (value.length < 10) {
      errors[field] = `${label} must be at least 10 characters.`;
    } else if (value.length > 2000) {
      errors[field] = `${label} cannot exceed 2000 characters.`;
    } else if (!allowedReportText.test(value)) {
      errors[field] =
        "Use English letters, numbers, spaces, and standard punctuation only.";
    } else if (!/[A-Za-z]/.test(value)) {
      errors[field] = `${label} must contain meaningful text.`;
    }
  }

  const additionalNotes = report.additional_notes.trim();
  if (additionalNotes.length > 2000) {
    errors.additional_notes = "Additional notes cannot exceed 2000 characters.";
  } else if (
    additionalNotes &&
    !allowedReportText.test(additionalNotes)
  ) {
    errors.additional_notes =
      "Use English letters, numbers, spaces, and standard punctuation only.";
  } else if (additionalNotes && !/[A-Za-z]/.test(additionalNotes)) {
    errors.additional_notes = "Additional notes must contain meaningful text.";
  }

  return errors;
}

function getSubmissionError(error) {
  const data = error?.response?.data;
  const detail = data?.detail || data?.message;
  if (typeof detail === "string") return detail;

  if (data && typeof data === "object") {
    const messages = Object.values(data)
      .flatMap((value) => (Array.isArray(value) ? value : [value]))
      .filter((value) => typeof value === "string");
    if (messages.length) return messages.join(" ");
  }

  return error?.message || "Unable to submit the HR interview report.";
}

function HRInterviewReportModal({ interview, onClose, onSubmitted }) {
  const [report, setReport] = useState({
    result: "",
    technical_skills_rating: "",
    communication_rating: "",
    problem_solving_rating: "",
    strengths: "",
    areas_for_improvement: "",
    feedback: "",
    additional_notes: "",
  });
  const [fieldErrors, setFieldErrors] = useState({});
  const [submitError, setSubmitError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);

  const updateField = (field, value) => {
    setReport((previous) => ({ ...previous, [field]: value }));
    setFieldErrors((previous) => ({ ...previous, [field]: "" }));
    setSubmitError("");
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (submittingRef.current) return;

    const validationErrors = validateReport(report);
    setFieldErrors(validationErrors);
    if (Object.keys(validationErrors).length) return;

    if (!interview?.application_id) {
      setSubmitError(
        "Application information is unavailable. Refresh the interview and try again.",
      );
      return;
    }

    submittingRef.current = true;
    setSubmitting(true);
    setSubmitError("");

    try {
      const response = await submitCompanyHRInterviewReport(
        interview.application_id,
        {
          result: report.result,
          technical_skills_rating: Number(report.technical_skills_rating),
          communication_rating: Number(report.communication_rating),
          problem_solving_rating: Number(report.problem_solving_rating),
          strengths: report.strengths.trim(),
          areas_for_improvement: report.areas_for_improvement.trim(),
          feedback: report.feedback.trim(),
          additional_notes: report.additional_notes.trim(),
        },
      );

      if (response?.interview?.status !== "COMPLETED") {
        throw new Error(
          "The server did not confirm that the interview was completed.",
        );
      }

      await onSubmitted(response);
      onClose();
    } catch (error) {
      const message = getSubmissionError(error);
      setSubmitError(message);
      toast.error(message);
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  const fieldClassName =
    "w-full rounded-xl border border-border bg-background px-3 py-2.5 text-sm text-text outline-none focus:border-primary focus:ring-2 focus:ring-primary/10";

  return (
    <div
      className="fixed inset-0 z-[120] flex items-center justify-center overflow-y-auto bg-slate-950/65 px-4 py-6 backdrop-blur-sm"
      onClick={() => {
        if (!submitting) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="hr-interview-report-title"
        className="my-auto max-h-full w-full max-w-2xl overflow-y-auto rounded-2xl border border-border bg-surface p-5 shadow-2xl sm:p-6"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2
              id="hr-interview-report-title"
              className="text-xl font-bold text-text"
            >
              Complete HR Interview
            </h2>
            <p className="mt-1 text-sm text-text-secondary">
              Submit the interview report to complete this interview.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={submitting}
            aria-label="Close report"
            className="rounded-lg p-2 text-text-secondary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-50"
          >
            <XCircle size={20} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          <div>
            <label
              htmlFor="hr-report-result"
              className="mb-1.5 block text-sm font-semibold text-text"
            >
              Hiring decision
            </label>
            <select
              id="hr-report-result"
              required
              value={report.result}
              onChange={(event) => updateField("result", event.target.value)}
              className={fieldClassName}
              aria-invalid={Boolean(fieldErrors.result)}
            >
              <option value="">Select a result</option>
              <option value="HIRED">Hired</option>
              <option value="REJECTED">Rejected</option>
            </select>
            <p className="mt-1 text-xs leading-5 text-text-secondary">
              Choose the company’s final decision following the interview.
            </p>
            {fieldErrors.result && (
              <p className="mt-1 text-xs text-rose-700">
                {fieldErrors.result}
              </p>
            )}
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            {[
              ["technical_skills_rating", "Technical skills"],
              ["communication_rating", "Communication"],
              ["problem_solving_rating", "Problem solving"],
            ].map(([field, label]) => (
              <div key={field}>
                <label
                  htmlFor={`hr-report-${field}`}
                  className="mb-1.5 block text-sm font-semibold text-text"
                >
                  {label} (1–10)
                </label>
                <p className="mb-1 text-xs leading-5 text-text-secondary">
                  Rate the candidate from 1 (needs development) to 10 (excellent).
                </p>
                <input
                  id={`hr-report-${field}`}
                  type="number"
                  min="1"
                  max="10"
                  step="1"
                  required
                  value={report[field]}
                  onChange={(event) => updateField(field, event.target.value)}
                  className={fieldClassName}
                  aria-invalid={Boolean(fieldErrors[field])}
                />
                {fieldErrors[field] && (
                  <p className="mt-1 text-xs text-rose-700">
                    {fieldErrors[field]}
                  </p>
                )}
              </div>
            ))}
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            {[
              {
                field: "strengths",
                label: "Strengths",
                description:
                  "Describe the candidate's positive qualities and interview performance.",
              },
              {
                field: "areas_for_improvement",
                label: "Areas for Improvement",
                description:
                  "Share constructive skills or areas the candidate could develop.",
              },
            ].map(({ field, label, description }) => (
              <div key={field}>
                <label
                  htmlFor={`hr-report-${field}`}
                  className="mb-1.5 block text-sm font-semibold text-text"
                >
                  {label}
                </label>
                <p className="mb-1 text-xs leading-5 text-text-secondary">
                  {description}
                </p>
                <textarea
                  id={`hr-report-${field}`}
                  required
                  minLength="10"
                  maxLength="2000"
                  rows="4"
                  value={report[field]}
                  onChange={(event) => updateField(field, event.target.value)}
                  className={`${fieldClassName} resize-y`}
                  aria-invalid={Boolean(fieldErrors[field])}
                />
                {fieldErrors[field] && (
                  <p className="mt-1 text-xs text-rose-700">
                    {fieldErrors[field]}
                  </p>
                )}
              </div>
            ))}
          </div>

          <div>
            <label
              htmlFor="hr-report-feedback"
              className="mb-1.5 block text-sm font-semibold text-text"
            >
              Overall Feedback
            </label>
            <p className="mb-1 text-xs leading-5 text-text-secondary">
              Provide a detailed summary of the candidate's interview evaluation.
            </p>
            <textarea
              id="hr-report-feedback"
              required
              minLength="10"
              maxLength="3000"
              rows="4"
              value={report.feedback}
              onChange={(event) => updateField("feedback", event.target.value)}
              className={`${fieldClassName} resize-y`}
              aria-invalid={Boolean(fieldErrors.feedback)}
            />
            {fieldErrors.feedback && (
              <p className="mt-1 text-xs text-rose-700">
                {fieldErrors.feedback}
              </p>
            )}
          </div>

          <div>
            <label
              htmlFor="hr-report-additional-notes"
              className="mb-1.5 block text-sm font-semibold text-text"
            >
              Additional notes (private, optional)
            </label>
            <textarea
              id="hr-report-additional-notes"
              maxLength="2000"
              rows="3"
              value={report.additional_notes}
              onChange={(event) =>
                updateField("additional_notes", event.target.value)
              }
              className={`${fieldClassName} resize-y`}
              aria-invalid={Boolean(fieldErrors.additional_notes)}
            />
            {fieldErrors.additional_notes && (
              <p className="mt-1 text-xs text-rose-700">
                {fieldErrors.additional_notes}
              </p>
            )}
          </div>

          {submitError && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-700"
            >
              <AlertCircle size={17} className="mt-0.5 shrink-0" />
              <span>{submitError}</span>
            </div>
          )}

          <div className="flex flex-col-reverse gap-3 border-t border-border pt-4 sm:flex-row sm:justify-end">
            <button
              type="button"
              onClick={onClose}
              disabled={submitting}
              className="rounded-xl border border-border px-4 py-2.5 text-sm font-semibold text-text transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-50"
            >
              Close
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center justify-center gap-2 rounded-xl bg-primary px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? "Submitting..." : "Submit report"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

export default HRInterviewReportModal;
