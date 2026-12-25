import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { AlertCircle, CheckCircle2, Loader2, ShieldCheck } from "lucide-react";

import { confirmCandidateEmailChange } from "../../../services/authService";

function VerifyEmailChange() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const token = searchParams.get("token");
  const [status, setStatus] = useState(token ? "verifying" : "error");
  const [errorMessage, setErrorMessage] = useState(
    token ? "" : "This email verification link is incomplete.",
  );
  const [updatedEmail, setUpdatedEmail] = useState("");
  const verificationRequest = useRef(null);

  useEffect(() => {
    if (!token) {
      return undefined;
    }

    let active = true;
    const cachedRequest = verificationRequest.current;
    const request =
      cachedRequest?.token === token
        ? cachedRequest.promise
        : confirmCandidateEmailChange(token);

    verificationRequest.current = { token, promise: request };

    request
      .then((result) => {
        if (active) {
          setUpdatedEmail(result.email);
          setStatus("success");
        }
      })
      .catch((error) => {
        if (!active) {
          return;
        }

        const responseMessage =
          error.response?.data?.token?.[0] ||
          error.response?.data?.email?.[0] ||
          error.response?.data?.detail ||
          error.response?.data?.message;

        setErrorMessage(
          responseMessage ||
            "Unable to verify this email change. Check your connection and try opening the link again.",
        );
        setStatus("error");
      });

    return () => {
      active = false;
    };
  }, [token]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-4">
        <section className="w-full rounded-2xl border border-border bg-surface p-6 shadow-sm sm:p-8">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-primary/10 text-primary">
            {status === "verifying" ? (
              <Loader2 size={22} className="animate-spin" />
            ) : status === "success" ? (
              <CheckCircle2 size={22} />
            ) : status === "error" ? (
              <AlertCircle size={22} />
            ) : (
              <ShieldCheck size={22} />
            )}
          </div>

          <h1 className="mt-5 text-2xl font-bold text-text">
            {status === "success"
              ? "Email address verified"
              : status === "error"
                ? "Email verification unavailable"
                : "Verifying your new email"}
          </h1>

          {status === "success" ? (
            <>
              <p className="mt-2 break-all text-sm leading-6 text-text-secondary">
                Your registered email is now{" "}
                <span className="font-semibold text-text">
                  {updatedEmail}
                </span>
                .
              </p>
              {errorMessage && (
                <p className="mt-2 text-sm text-amber-700" role="alert">
                  {errorMessage}
                </p>
              )}
            </>
          ) : status === "error" ? (
            <p className="mt-2 text-sm leading-6 text-red-600" role="alert">
              {errorMessage}
            </p>
          ) : (
            <p className="mt-2 text-sm leading-6 text-text-secondary">
              Please wait while HireFlow verifies your email-change link.
            </p>
          )}

          <div className="mt-6 flex flex-col gap-3 sm:flex-row">
            {status === "verifying" && (
              <button
                type="button"
                disabled
                className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-primary px-5 py-2.5 text-sm font-semibold text-white opacity-70"
              >
                <Loader2 size={16} className="animate-spin" />
                Verifying...
              </button>
            )}
            {status !== "verifying" && (
              <button
                type="button"
                onClick={() => navigate("/login")}
                className="min-h-11 rounded-lg border border-border px-5 py-2.5 text-sm font-semibold text-text transition hover:bg-background"
              >
                {status === "success" ? "Go to Login" : "Return to Login"}
              </button>
            )}
          </div>
        </section>
    </main>
  );
}

export default VerifyEmailChange;
