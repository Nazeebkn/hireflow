import { useEffect, useState } from "react";
import { X } from "lucide-react";

import {
  getCandidateOffer,
  getCandidateOfferPDF,
} from "../../../services/candidate/candidateOfferLetterService";

const formatDate = (value) => {
  if (!value) {
    return "Not provided";
  }

  return new Date(`${value}T00:00:00`).toLocaleDateString(undefined, {
    year: "numeric",
    month: "long",
    day: "numeric",
  });
};

const CandidateOfferLetterViewer = ({ offerId, applicationId, onClose }) => {
  const [offer, setOffer] = useState(null);
  const [pdfUrl, setPdfUrl] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [pdfError, setPdfError] = useState("");
  const [retryCount, setRetryCount] = useState(0);

  useEffect(() => {
    let active = true;
    let objectUrl = "";

    const loadOffer = async () => {
      try {
        const offerData = await getCandidateOffer(offerId, applicationId);
        if (!active) {
          return;
        }
        setOffer(offerData);
        setError("");

        try {
          const pdfBlob = await getCandidateOfferPDF(
            offerId,
            false,
            applicationId,
          );
          if (active) {
            objectUrl = URL.createObjectURL(pdfBlob);
            setPdfUrl(objectUrl);
            setPdfError("");
          }
        } catch (pdfLoadError) {
          if (active) {
            setPdfError(
              pdfLoadError?.response?.data?.detail ||
                "The offer details loaded, but the PDF preview is unavailable."
            );
          }
        }
      } catch (loadError) {
        if (active) {
          setError(
            loadError?.response?.data?.detail ||
              loadError?.response?.data?.message ||
              "Unable to load this offer letter. Please try again."
          );
        }
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    };

    loadOffer();

    return () => {
      active = false;
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [offerId, applicationId, retryCount]);

  const handleRetry = () => {
    setLoading(true);
    setError("");
    setPdfError("");
    setOffer(null);
    setPdfUrl("");
    setRetryCount((count) => count + 1);
  };

  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-950/60 p-3 sm:p-6"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="candidate-offer-title"
        className="flex max-h-[92vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-2xl"
      >
        <header className="flex items-start justify-between gap-4 border-b border-border px-5 py-4 sm:px-7">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-primary">
              Employment offer
            </p>
            <h2
              id="candidate-offer-title"
              className="mt-1 text-xl font-bold text-text sm:text-2xl"
            >
              Offer Letter
            </h2>
            {offer && (
              <p className="mt-1 text-sm text-text-secondary">
                {offer.job_title} · {offer.company_name}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close offer letter"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border text-text-secondary transition hover:bg-background hover:text-text"
          >
            <X size={18} />
          </button>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-6">
          {loading ? (
            <div className="flex min-h-64 items-center justify-center text-sm text-text-secondary">
              Loading your offer letter...
            </div>
          ) : error ? (
            <div className="rounded-xl border border-red-200 bg-red-50 p-5 text-center">
              <p role="alert" className="text-sm font-medium text-red-800">
                {error}
              </p>
              <button
                type="button"
                onClick={handleRetry}
                className="mt-4 rounded-lg bg-red-700 px-4 py-2 text-sm font-semibold text-white hover:bg-red-800"
              >
                Try again
              </button>
            </div>
          ) : (
            <div className="grid gap-5 lg:grid-cols-[minmax(260px,0.8fr)_minmax(0,1.5fr)]">
              <div className="space-y-4">
                <section className="rounded-xl border border-border bg-background p-4 sm:p-5">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <h3 className="font-semibold text-text">
                        Offer details
                      </h3>
                      <p className="mt-1 text-sm text-text-secondary">
                        {offer.job_title} at {offer.company_name}
                      </p>
                    </div>
                    <span className="rounded-full bg-emerald-100 px-2.5 py-1 text-xs font-bold text-emerald-800">
                      {offer.status}
                    </span>
                  </div>

                  <dl className="mt-5 grid grid-cols-2 gap-x-4 gap-y-4 text-sm">
                    <div>
                      <dt className="text-xs text-text-secondary">
                        Compensation
                      </dt>
                      <dd className="mt-1 font-semibold text-text">
                        {offer.salary_currency} {offer.salary_ctc}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-text-secondary">
                        Employment type
                      </dt>
                      <dd className="mt-1 font-semibold text-text">
                        {offer.employment_type}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-text-secondary">
                        Joining date
                      </dt>
                      <dd className="mt-1 font-semibold text-text">
                        {formatDate(offer.joining_date)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-text-secondary">
                        Offer expires
                      </dt>
                      <dd className="mt-1 font-semibold text-text">
                        {formatDate(offer.offer_expiry_date)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-text-secondary">
                        Work location
                      </dt>
                      <dd className="mt-1 font-semibold text-text">
                        {offer.work_location}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-text-secondary">
                        Department
                      </dt>
                      <dd className="mt-1 font-semibold text-text">
                        {offer.department || "Not provided"}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-text-secondary">
                        Probation
                      </dt>
                      <dd className="mt-1 font-semibold text-text">
                        {offer.probation_period_months} months
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-text-secondary">
                        Working hours
                      </dt>
                      <dd className="mt-1 font-semibold text-text">
                        {offer.working_hours_per_week} hours/week
                      </dd>
                    </div>
                  </dl>

                  <div className="mt-5 border-t border-border pt-4">
                    <h4 className="text-sm font-semibold text-text">
                      Terms and conditions
                    </h4>
                    <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-text-secondary">
                      {offer.terms_and_conditions}
                    </p>
                  </div>

                  <div className="mt-5 border-t border-border pt-4">
                    <h4 className="text-sm font-semibold text-text">
                      Authorized signatory
                    </h4>
                    <p className="mt-2 text-sm font-medium text-text">
                      {offer.authorized_signatory_name}
                    </p>
                    <p className="text-sm text-text-secondary">
                      {offer.authorized_signatory_designation}
                    </p>
                  </div>
                </section>
              </div>

              <section className="flex min-h-[420px] flex-col overflow-hidden rounded-xl border border-border bg-background">
                <div className="flex items-center justify-between border-b border-border px-4 py-3">
                  <h3 className="text-sm font-semibold text-text">
                    PDF preview
                  </h3>
                  <span className="text-xs text-text-secondary">
                    Generated offer document
                  </span>
                </div>
                {pdfError ? (
                  <div className="flex flex-1 flex-col items-center justify-center p-6 text-center">
                    <p role="alert" className="text-sm text-red-700">
                      {pdfError}
                    </p>
                    <button
                      type="button"
                      onClick={handleRetry}
                      className="mt-3 text-sm font-semibold text-primary hover:underline"
                    >
                      Reload offer
                    </button>
                  </div>
                ) : pdfUrl ? (
                  <iframe
                    title="Offer letter PDF preview"
                    src={pdfUrl}
                    className="min-h-[520px] w-full flex-1 bg-white"
                  />
                ) : (
                  <div className="flex flex-1 items-center justify-center text-sm text-text-secondary">
                    Loading PDF preview...
                  </div>
                )}
              </section>
            </div>
          )}
        </div>
      </section>
    </div>
  );
};

export default CandidateOfferLetterViewer;
