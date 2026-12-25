import { useCallback, useEffect, useRef, useState } from "react";
import { CreditCard, RefreshCw, Sparkles } from "lucide-react";

import ConfirmActionDialog from "../jobs/ConfirmActionDialog";
import {
  createCompanyAICreditPackOrder,
  getCompanyAICreditPurchaseOptions,
  loadRazorpayCheckout,
  verifyCompanySubscriptionPayment,
} from "../../../services/company/subscriptionService";

function getErrorMessage(error, fallback) {
  const detail = error?.response?.data?.detail;
  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail)) {
    return detail.filter(Boolean).join(" ");
  }
  return error?.message || fallback;
}

function formatCurrency(amount, currency) {
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
    }).format(Number(amount));
  } catch {
    return `${currency} ${amount}`;
  }
}

function isValidOptions(options) {
  return (
    options &&
    Array.isArray(options.packages) &&
    Number.isSafeInteger(options.monthly_ai_credits_remaining) &&
    options.monthly_ai_credits_remaining >= 0 &&
    Number.isSafeInteger(options.purchased_ai_credits_remaining) &&
    options.purchased_ai_credits_remaining >= 0 &&
    Number.isSafeInteger(options.total_ai_credits_remaining) &&
    options.total_ai_credits_remaining >= 0 &&
    options.packages.every(
      (pack) =>
        Number.isSafeInteger(pack?.id) &&
        typeof pack?.name === "string" &&
        Number.isSafeInteger(pack?.credits) &&
        pack.credits > 0 &&
        Number.isFinite(Number(pack?.price)) &&
        Number(pack.price) > 0 &&
        typeof pack?.currency === "string" &&
        pack.currency.length === 3
    )
  );
}

function isValidOrder(order, pack) {
  return (
    order &&
    typeof order.razorpay_order_id === "string" &&
    order.razorpay_order_id &&
    typeof order.razorpay_key_id === "string" &&
    order.razorpay_key_id &&
    Number.isSafeInteger(order.amount) &&
    order.amount > 0 &&
    typeof order.currency === "string" &&
    order.currency &&
    Number.isSafeInteger(order.payment_id) &&
    order.subscription_id === null &&
    order.ai_credit_pack_name === pack.name &&
    order.ai_credit_credits === pack.credits
  );
}

function AICreditPurchasePanel({ onPurchaseComplete }) {
  const [options, setOptions] = useState(null);
  const [loading, setLoading] = useState(true);
  const [optionsError, setOptionsError] = useState("");
  const [notice, setNotice] = useState(null);
  const [selectedPack, setSelectedPack] = useState(null);
  const [confirmationOpen, setConfirmationOpen] = useState(false);
  const [purchaseBusy, setPurchaseBusy] = useState(false);
  const purchaseInFlightRef = useRef(false);
  const checkoutSettledRef = useRef(false);

  const refreshOptions = useCallback(async (signal) => {
    setLoading(true);
    setOptionsError("");
    try {
      const response = await getCompanyAICreditPurchaseOptions({ signal });
      if (!isValidOptions(response)) {
        throw new Error("The AI credit purchase options response was invalid.");
      }
      setOptions(response);
      return true;
    } catch (error) {
      if (signal?.aborted) {
        return false;
      }
      setOptionsError(
        getErrorMessage(
          error,
          "AI credit purchase options could not be loaded."
        )
      );
      return false;
    } finally {
      if (!signal?.aborted) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    queueMicrotask(() => {
      if (!controller.signal.aborted) {
        void refreshOptions(controller.signal);
      }
    });
    return () => controller.abort();
  }, [refreshOptions]);

  const refreshAfterCheckout = useCallback(async () => {
    await refreshOptions();
    await onPurchaseComplete?.();
  }, [onPurchaseComplete, refreshOptions]);

  const openConfirmation = (pack) => {
    setSelectedPack(pack);
    setNotice(null);
    setConfirmationOpen(true);
  };

  const closeConfirmation = () => {
    if (purchaseInFlightRef.current) {
      return;
    }
    setConfirmationOpen(false);
    setSelectedPack(null);
  };

  const handlePurchase = async () => {
    if (!selectedPack || purchaseInFlightRef.current) {
      return;
    }

    purchaseInFlightRef.current = true;
    checkoutSettledRef.current = false;
    setPurchaseBusy(true);
    setNotice(null);
    try {
      const order = await createCompanyAICreditPackOrder(selectedPack.id);
      if (!isValidOrder(order, selectedPack)) {
        throw new Error("The AI credit payment order was invalid.");
      }

      const RazorpayCheckout = await loadRazorpayCheckout();
      const settleWithoutVerification = async (message, type = "info") => {
        if (checkoutSettledRef.current) {
          return;
        }
        checkoutSettledRef.current = true;
        purchaseInFlightRef.current = false;
        setPurchaseBusy(false);
        setConfirmationOpen(false);
        setNotice({ type, message });
        await refreshAfterCheckout();
      };

      const checkout = new RazorpayCheckout({
        key: order.razorpay_key_id,
        amount: order.amount,
        currency: order.currency,
        name: "HireFlow",
        description: `${selectedPack.credits} AI credits`,
        order_id: order.razorpay_order_id,
        handler: async (response) => {
          if (checkoutSettledRef.current) {
            return;
          }
          checkoutSettledRef.current = true;
          try {
            const result = await verifyCompanySubscriptionPayment(response);
            if (
              result?.payment_status !== "SUCCESS" ||
              result.ai_credit_credits !== selectedPack.credits
            ) {
              throw new Error(
                "The payment has not been confirmed. No credits were added."
              );
            }
            setNotice({
              type: "success",
              message: `${selectedPack.credits} AI credits were added to your company wallet.`,
            });
          } catch (error) {
            setNotice({
              type: "error",
              message: getErrorMessage(
                error,
                "Payment verification failed. Credits have not been added."
              ),
            });
          } finally {
            purchaseInFlightRef.current = false;
            setPurchaseBusy(false);
            setConfirmationOpen(false);
            await refreshAfterCheckout();
          }
        },
        modal: {
          ondismiss: () => {
            void settleWithoutVerification(
              "Checkout was closed. The purchase remains unconfirmed and no credits were added."
            );
          },
        },
        theme: { color: "#2563eb" },
      });

      checkout.on("payment.failed", () => {
        void settleWithoutVerification(
          "The payment was not confirmed. No credits were added.",
          "error"
        );
      });

      setConfirmationOpen(false);
      setSelectedPack(null);
      checkout.open();
    } catch (error) {
      setNotice({
        type: "error",
        message: getErrorMessage(
          error,
          "The AI credit purchase could not be started."
        ),
      });
      setConfirmationOpen(false);
      purchaseInFlightRef.current = false;
      setPurchaseBusy(false);
      await refreshAfterCheckout();
    }
  };

  return (
    <section
      aria-labelledby="ai-credit-purchase-heading"
      aria-busy={loading || purchaseBusy}
      className="rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6"
    >
      <header className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <div className="flex items-center gap-2 text-primary">
            <Sparkles aria-hidden="true" size={18} />
            <p className="text-xs font-semibold uppercase tracking-wide">
              AI credit wallet
            </p>
          </div>
          <h2
            id="ai-credit-purchase-heading"
            className="mt-1 text-lg font-bold text-text"
          >
            Buy AI Credits
          </h2>
          <p className="mt-1 text-sm leading-6 text-text-secondary">
            Monthly subscription credits are used first. Purchased credits
            remain available after monthly renewal.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void refreshOptions()}
          disabled={loading || purchaseBusy}
          className="inline-flex min-h-10 items-center justify-center gap-2 self-start rounded-lg border border-border px-3 py-2 text-sm font-semibold text-primary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-60"
        >
          <RefreshCw
            aria-hidden="true"
            className={loading ? "animate-spin" : ""}
            size={16}
          />
          Refresh balance
        </button>
      </header>

      {optionsError && (
        <div
          role="alert"
          className="mt-4 flex flex-col gap-3 rounded-xl border border-error/20 bg-error/5 p-4 sm:flex-row sm:items-center sm:justify-between"
        >
          <p className="text-sm leading-6 text-error">{optionsError}</p>
          <button
            type="button"
            onClick={() => void refreshOptions()}
            disabled={loading}
            className="min-h-9 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white disabled:opacity-60"
          >
            Retry
          </button>
        </div>
      )}

      {options && (
        <>
          <dl className="mt-5 grid gap-3 sm:grid-cols-3">
            {[
              [
                "Monthly credits remaining",
                options.monthly_ai_credits_remaining,
              ],
              [
                "Purchased credits remaining",
                options.purchased_ai_credits_remaining,
              ],
              ["Total credits available", options.total_ai_credits_remaining],
            ].map(([label, value]) => (
              <div
                key={label}
                className="rounded-xl border border-border bg-background/60 p-4"
              >
                <dt className="text-xs font-medium text-text-secondary">
                  {label}
                </dt>
                <dd className="mt-1 text-xl font-bold text-text">{value}</dd>
              </div>
            ))}
          </dl>

          <div className="mt-6">
            <h3 className="text-sm font-semibold text-text">
              Available credit packages
            </h3>
            {options.packages.length === 0 ? (
              <p className="mt-3 rounded-xl border border-border bg-background/60 p-4 text-sm text-text-secondary">
                Credit packages are not currently available. Please contact
                your administrator.
              </p>
            ) : (
              <div className="mt-3 grid gap-3 md:grid-cols-3">
                {options.packages.map((pack) => (
                  <article
                    key={pack.id}
                    className="flex flex-col rounded-xl border border-border p-4"
                  >
                    <p className="text-sm font-semibold text-text">
                      {pack.name}
                    </p>
                    {pack.description && (
                      <p className="mt-1 text-sm leading-5 text-text-secondary">
                        {pack.description}
                      </p>
                    )}
                    <p className="mt-1 text-2xl font-bold text-text">
                      {pack.credits.toLocaleString()} credits
                    </p>
                    <p className="mt-2 text-sm text-text-secondary">
                      {formatCurrency(pack.price, pack.currency)}
                    </p>
                    <button
                      type="button"
                      onClick={() => openConfirmation(pack)}
                      disabled={purchaseBusy || loading}
                      className="mt-4 inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      <CreditCard aria-hidden="true" size={16} />
                      Buy package
                    </button>
                  </article>
                ))}
              </div>
            )}
          </div>
        </>
      )}

      {notice && (
        <p
          role={notice.type === "error" ? "alert" : "status"}
          className={`mt-4 rounded-xl border px-4 py-3 text-sm leading-6 ${
            notice.type === "success"
              ? "border-success/20 bg-success/5 text-success"
              : notice.type === "error"
                ? "border-error/20 bg-error/5 text-error"
                : "border-border bg-background/60 text-text-secondary"
          }`}
        >
          {notice.message}
        </p>
      )}

      <ConfirmActionDialog
        open={confirmationOpen}
        title="Confirm AI credit purchase"
        message={
          selectedPack
            ? `Purchase ${selectedPack.credits.toLocaleString()} ${selectedPack.name} credits for ${formatCurrency(
                selectedPack.price,
                selectedPack.currency
              )}? Credits are added only after Razorpay confirms payment.`
            : ""
        }
        confirmLabel="Continue to payment"
        cancelLabel="Cancel"
        loading={purchaseBusy}
        loadingLabel="Preparing payment..."
        onConfirm={handlePurchase}
        onCancel={closeConfirmation}
      />
    </section>
  );
}

export default AICreditPurchasePanel;
