import { useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  ShieldCheck,
  X,
} from "lucide-react";

import {
  getAccountProfile,
  requestCandidateEmailChange,
} from "../../../services/authService";
import { validateEmail } from "../../../utils/validation";

function getErrorMessage(error, fallback) {
  const responseData = error.response?.data;
  const detail = responseData?.detail || responseData?.message;

  if (typeof detail === "string") {
    return detail;
  }

  if (Array.isArray(detail) && detail.length > 0) {
    return detail[0];
  }

  return fallback;
}

function AccountSecurityDrawer({ isOpen, onClose }) {
  const [account, setAccount] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [isChangeModalOpen, setIsChangeModalOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [emailError, setEmailError] = useState("");
  const [requestError, setRequestError] = useState("");
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (!isOpen) {
      return undefined;
    }

    let active = true;

    getAccountProfile()
      .then((data) => {
        if (active) {
          setAccount(data);
        }
      })
      .catch((error) => {
        if (active) {
          setLoadError(
            getErrorMessage(
              error,
              "Unable to load your account details. Please try again.",
            ),
          );
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, [isOpen]);

  if (!isOpen) {
    return null;
  }

  const openChangeModal = () => {
    setEmail("");
    setEmailError("");
    setRequestError("");
    setNotice("");
    setIsChangeModalOpen(true);
  };

  const closeChangeModal = () => {
    if (saving) {
      return;
    }

    setIsChangeModalOpen(false);
  };

  const handleSubmit = async (event) => {
    event.preventDefault();

    const validationError = validateEmail(email);
    if (validationError) {
      setEmailError(validationError);
      setRequestError("");
      return;
    }

    setSaving(true);
    setEmailError("");
    setRequestError("");

    try {
      const result = await requestCandidateEmailChange(email.trim());
      setAccount((currentAccount) => ({
        ...currentAccount,
        pending_email: result.pending_email,
      }));
      setNotice(
        result.message ||
          "A verification link has been sent to your new email address.",
      );
      setIsChangeModalOpen(false);
    } catch (error) {
      const backendEmailError = error.response?.data?.email;
      if (Array.isArray(backendEmailError) && backendEmailError.length > 0) {
        setEmailError(backendEmailError[0]);
      } else {
        setRequestError(
          getErrorMessage(
            error,
            "Unable to request an email change. Please try again.",
          ),
        );
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50">
      <button
        type="button"
        className="absolute inset-0 h-full w-full cursor-default bg-black/40"
        onClick={onClose}
        aria-label="Close account security"
      />

      <aside className="absolute right-0 top-0 flex h-full w-full max-w-2xl flex-col border-l border-border bg-surface shadow-2xl">
        <div className="flex shrink-0 items-center justify-between border-b border-border px-6 py-5">
          <div>
            <h2 className="text-xl font-semibold text-text">
              Account Security
            </h2>
            <p className="mt-1 text-sm text-text-secondary">
              Manage the email address used to sign in to your account.
            </p>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="flex h-9 w-9 items-center justify-center rounded-lg text-text-secondary transition hover:bg-background hover:text-text"
            aria-label="Close account security"
          >
            <X size={20} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-6">
          <section className="rounded-2xl border border-border bg-surface p-5">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                <ShieldCheck size={20} />
              </div>
              <div className="min-w-0 flex-1">
                <h3 className="font-semibold text-text">
                  Registered email
                </h3>
                <p className="mt-1 text-sm text-text-secondary">
                  This is the email address associated with your HireFlow
                  account and sign-in.
                </p>

                {loading ? (
                  <div
                    className="mt-4 flex items-center gap-2 text-sm text-text-secondary"
                    role="status"
                  >
                    <Loader2 size={16} className="animate-spin" />
                    Loading account email...
                  </div>
                ) : loadError ? (
                  <p
                    className="mt-4 flex items-start gap-2 text-sm text-red-600"
                    role="alert"
                  >
                    <AlertCircle size={17} className="mt-0.5 shrink-0" />
                    {loadError}
                  </p>
                ) : (
                  <>
                    <p className="mt-4 break-all text-base font-medium text-text">
                      {account?.email}
                    </p>

                    {account?.pending_email && (
                      <p className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                        Verification is pending for{" "}
                        <span className="font-semibold">
                          {account.pending_email}
                        </span>
                        . Your current email remains active until you verify
                        the new address.
                      </p>
                    )}
                  </>
                )}

                {notice && (
                  <p
                    className="mt-3 flex items-start gap-2 text-sm text-emerald-700"
                    role="status"
                  >
                    <CheckCircle2 size={17} className="mt-0.5 shrink-0" />
                    {notice}
                  </p>
                )}

                <button
                  type="button"
                  onClick={openChangeModal}
                  disabled={loading || Boolean(loadError)}
                  className="mt-5 inline-flex min-h-10 items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Change Email
                </button>
              </div>
            </div>
          </section>
        </div>
      </aside>

      {isChangeModalOpen && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center overflow-y-auto bg-black/50 p-4">
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="change-email-title"
            className="w-full max-w-md rounded-2xl border border-border bg-surface p-6 shadow-2xl"
          >
            <div className="flex items-start justify-between gap-4">
              <div>
                <h3
                  id="change-email-title"
                  className="text-lg font-semibold text-text"
                >
                  Change email address
                </h3>
                <p className="mt-1 text-sm leading-6 text-text-secondary">
                  We&apos;ll send a verification link to the new address.
                  Your current email will stay active until verification.
                </p>
              </div>
              <button
                type="button"
                onClick={closeChangeModal}
                disabled={saving}
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-text-secondary transition hover:bg-background hover:text-text disabled:opacity-50"
                aria-label="Close email change form"
              >
                <X size={19} />
              </button>
            </div>

            <form className="mt-5 space-y-4" onSubmit={handleSubmit} noValidate>
              <div>
                <label
                  htmlFor="candidate-new-email"
                  className="mb-1.5 block text-sm font-medium text-text"
                >
                  New email address
                </label>
                <input
                  id="candidate-new-email"
                  type="email"
                  autoComplete="email"
                  value={email}
                  onChange={(event) => {
                    setEmail(event.target.value);
                    setEmailError("");
                    setRequestError("");
                  }}
                  aria-invalid={Boolean(emailError)}
                  aria-describedby={
                    emailError ? "candidate-new-email-error" : undefined
                  }
                  className="w-full rounded-xl border border-border bg-background px-3.5 py-3 text-sm text-text outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/20"
                  placeholder="you@example.com"
                  disabled={saving}
                />
                {emailError && (
                  <p
                    id="candidate-new-email-error"
                    className="mt-1.5 text-sm text-red-600"
                    role="alert"
                  >
                    {emailError}
                  </p>
                )}
              </div>

              {requestError && (
                <p className="text-sm text-red-600" role="alert">
                  {requestError}
                </p>
              )}

              <div className="flex flex-col-reverse gap-3 pt-1 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  onClick={closeChangeModal}
                  disabled={saving}
                  className="rounded-lg border border-border px-4 py-2.5 text-sm font-semibold text-text transition hover:bg-background disabled:opacity-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-white transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {saving && <Loader2 size={16} className="animate-spin" />}
                  {saving ? "Sending..." : "Send verification link"}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </div>
  );
}

export default AccountSecurityDrawer;
