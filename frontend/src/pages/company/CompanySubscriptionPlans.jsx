import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useReducer,
} from "react";
import {
  AlertCircle,
  CheckCircle2,
  Info,
  RefreshCw,
} from "lucide-react";

import CompanyDashboardLayout from "../../components/company/dashboard/CompanyDashboardLayout";
import ConfirmActionDialog from "../../components/company/jobs/ConfirmActionDialog";
import CurrentSubscriptionCard from "../../components/company/subscription/CurrentSubscriptionCard";
import AICreditPurchasePanel from "../../components/company/subscription/AICreditPurchasePanel";
import SubscriptionActionSuccessDialog from "../../components/company/subscription/SubscriptionActionSuccessDialog";
import PlanSelectionConfirmation from "../../components/company/subscription/PlanSelectionConfirmation";
import SubscriptionPaymentStatus from "../../components/company/subscription/SubscriptionPaymentStatus";
import SubscriptionPlanCard from "../../components/company/subscription/SubscriptionPlanCard";
import { getCompanyProfile } from "../../services/company/companyService";
import {
  createCompanySubscription,
  createCompanySubscriptionOrder,
  cancelCompanySubscriptionDowngrade,
  getCompanySubscriptionDowngrade,
  requestCompanySubscriptionDowngrade,
  getActiveCompanySubscription,
  getCompanySubscriptionPlans,
  getCompanySubscriptions,
  getCompanySubscriptionCancellation,
  getCompanySubscriptionUpgradeQuote,
  requestCompanySubscriptionCancellation,
  requestCompanySubscriptionReactivation,
  getPendingCompanySubscriptionPayment,
  reconcileCompanySubscriptionPayment,
  loadRazorpayCheckout,
  verifyCompanySubscriptionPayment,
} from "../../services/company/subscriptionService";
import {
  formatDowngradeDate,
  getPlanChangeType,
  isCancellableDowngrade,
  isHigherPlanTier,
  isLowerPlanTier,
  isValidDowngradeMutationResponse,
  isValidDowngradeStatusResponse,
} from "./planDowngradeState";
import {
  getSubscriptionActionSuccessContent,
  submitSubscriptionAction,
  submitSubscriptionReactivation,
  subscriptionSuccessDialogReducer,
} from "./subscriptionReactivationState";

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

function getApiErrorMessage(error, fallback) {
  return (
    collectMessages(error.response?.data).join(" ") ||
    fallback
  );
}

function isValidUpgradeQuote(
  quote,
  plan,
  subscriptionId,
  requireQuoteToken = false
) {
  return (
    quote &&
    (quote.id === undefined || Number.isSafeInteger(quote.id)) &&
    quote.subscription_id === subscriptionId &&
    quote.target_plan?.id === plan.id &&
    quote.target_plan?.name === plan.name &&
    Number.isFinite(Number(quote.unused_value_credit)) &&
    Number(quote.unused_value_credit) >= 0 &&
    Number.isFinite(Number(quote.upgrade_amount)) &&
    Number(quote.upgrade_amount) > 0 &&
    quote.currency === plan.currency &&
    (!requireQuoteToken ||
      (typeof quote.quote_token === "string" && quote.quote_token))
  );
}

function isCancellationStatusResponse(response, subscriptionId) {
  return (
    response?.subscription_id === subscriptionId &&
    typeof response.status === "string" &&
    typeof response.cancellation_scheduled === "boolean" &&
    typeof response.message === "string" &&
    (response.cancellation_requested_at === null ||
      typeof response.cancellation_requested_at === "string") &&
    (response.effective_at === null ||
      typeof response.effective_at === "string") &&
    (!response.cancellation_scheduled ||
      (response.status === "ACTIVE" &&
        typeof response.cancellation_requested_at === "string" &&
        typeof response.effective_at === "string"))
  );
}

function formatCancellationDate(value) {
  if (typeof value !== "string" || !value.trim()) {
    return "the current expiry date";
  }

  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "the current expiry date";
  }

  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "long",
    timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
  }).format(date);
}

function isCapturePendingError(error) {
  const message = collectMessages(error.response?.data)
    .join(" ")
    .toLowerCase();
  return (
    error.response?.status === 409 &&
    message.includes("capture") &&
    message.includes("pending")
  );
}

function getOrderResponseError(order, subscriptionId) {
  if (
    !order ||
    typeof order.razorpay_order_id !== "string" ||
    !order.razorpay_order_id ||
    typeof order.razorpay_key_id !== "string" ||
    !order.razorpay_key_id ||
    !Number.isSafeInteger(order.amount) ||
    order.amount <= 0 ||
    typeof order.currency !== "string" ||
    !order.currency ||
    !Number.isSafeInteger(order.payment_id) ||
    order.subscription_id !== subscriptionId
  ) {
    return "The payment order response was incomplete or did not match the pending subscription.";
  }
  return "";
}

function CompanySubscriptionPlans() {
  const [companyProfile, setCompanyProfile] = useState(null);
  const [plans, setPlans] = useState([]);
  const [plansLoading, setPlansLoading] = useState(true);
  const [plansError, setPlansError] = useState("");
  const [activeSubscription, setActiveSubscription] = useState(null);
  const [displayedSubscription, setDisplayedSubscription] = useState(null);
  const [cancellationStatus, setCancellationStatus] = useState(null);
  const [cancellationStatusError, setCancellationStatusError] = useState("");
  const [downgradeRecord, setDowngradeRecord] = useState(null);
  const [downgradeStatusLoading, setDowngradeStatusLoading] = useState(true);
  const [downgradeStatusError, setDowngradeStatusError] = useState("");
  const [downgradeSubmitting, setDowngradeSubmitting] = useState(false);
  const [downgradeCancelDialogOpen, setDowngradeCancelDialogOpen] =
    useState(false);
  const [downgradeCancelError, setDowngradeCancelError] = useState("");
  const [downgradeCancelSubmitting, setDowngradeCancelSubmitting] =
    useState(false);
  const downgradeRequestInFlightRef = useRef(false);
  const downgradeCancelInFlightRef = useRef(false);
  const [cancellationDialogOpen, setCancellationDialogOpen] = useState(false);
  const [cancellationRequestError, setCancellationRequestError] = useState("");
  const [cancellationSubmitting, setCancellationSubmitting] = useState(false);
  const cancellationRequestInFlightRef = useRef(false);
  const [reactivationDialogOpen, setReactivationDialogOpen] = useState(false);
  const [reactivationRequestError, setReactivationRequestError] = useState("");
  const [reactivationSubmitting, setReactivationSubmitting] = useState(false);
  const reactivationRequestInFlightRef = useRef(false);
  const [subscriptionSuccess, dispatchSubscriptionSuccess] = useReducer(
    subscriptionSuccessDialogReducer,
    null
  );
  const [subscriptionLoading, setSubscriptionLoading] = useState(true);
  const [subscriptionError, setSubscriptionError] = useState("");
  const [recoveryLoading, setRecoveryLoading] = useState(true);
  const [recoveryError, setRecoveryError] = useState("");
  const [checkoutBlocked, setCheckoutBlocked] = useState(false);
  const [checkoutBlockReason, setCheckoutBlockReason] = useState("");
  const [paymentAttempts, setPaymentAttempts] = useState([]);
  const [attemptReconcileResults, setAttemptReconcileResults] = useState({});
  const [attemptReconcileBusyId, setAttemptReconcileBusyId] = useState(null);
  const [selectedPlan, setSelectedPlan] = useState(null);
  const [selectionError, setSelectionError] = useState("");
  const [feedback, setFeedback] = useState(null);
  const [checkoutAttempt, setCheckoutAttempt] = useState(null);
  const [paymentNotice, setPaymentNotice] = useState(null);
  const [verificationPayload, setVerificationPayload] = useState(null);
  const [paymentBusy, setPaymentBusy] = useState(false);
  const [selectionStage, setSelectionStage] = useState("");
  const checkoutInstanceRef = useRef(null);
  const checkoutOutcomeRef = useRef("idle");
  const checkoutOpenRef = useRef(false);
  const paymentFlowLockRef = useRef(false);
  const verificationInFlightRef = useRef(false);
  const reconciliationInFlightRef = useRef(false);
  const lastCheckoutResponseKeyRef = useRef("");

  const loadPlans = useCallback(async () => {
    setPlansLoading(true);
    setPlansError("");

    try {
      const data = await getCompanySubscriptionPlans();
      if (!Array.isArray(data)) {
        throw new Error("The subscription plans response was invalid.");
      }
      setPlans(data);
    } catch (error) {
      console.error("Failed to load company subscription plans:", error);
      setPlansError(
        getApiErrorMessage(
          error,
          "Available plans could not be loaded. Please try again."
        )
      );
    } finally {
      setPlansLoading(false);
    }
  }, []);

  const loadActiveSubscription = useCallback(async () => {
    setSubscriptionLoading(true);
    setSubscriptionError("");
    setCancellationStatus(null);
    setCancellationStatusError("");
    setDowngradeStatusLoading(true);
    setDowngradeStatusError("");

    try {
      const subscriptions = await getCompanySubscriptions();
      if (!Array.isArray(subscriptions)) {
        throw new Error("The company subscriptions response was invalid.");
      }

      const activeSubscriptionFromList = subscriptions.find(
        (subscription) => subscription?.status === "ACTIVE"
      );
      let currentSubscription =
        activeSubscriptionFromList || subscriptions[0] || null;
      let currentActiveSubscription =
        activeSubscriptionFromList || null;

      if (currentActiveSubscription) {
        try {
          const status = await getCompanySubscriptionCancellation(
            currentActiveSubscription.id
          );
          if (
            !isCancellationStatusResponse(
              status,
              currentActiveSubscription.id
            )
          ) {
            throw new Error(
              "The cancellation status response was invalid."
            );
          }

          setCancellationStatus(status);
          if (status.status !== currentActiveSubscription.status) {
            currentSubscription = {
              ...currentActiveSubscription,
              status: status.status,
            };
            currentActiveSubscription =
              status.status === "ACTIVE" ? currentSubscription : null;
          }
        } catch (error) {
          setCancellationStatus(null);
          setCancellationStatusError(
            getApiErrorMessage(
              error,
              "Cancellation status could not be verified. Refresh and try again."
            )
          );
        }

        try {
          const downgradeResponse = await getCompanySubscriptionDowngrade(
            activeSubscriptionFromList.id
          );
          if (
            !isValidDowngradeStatusResponse(
              downgradeResponse,
              activeSubscriptionFromList.id
            )
          ) {
            throw new Error("The downgrade status response was invalid.");
          }

          setDowngradeRecord(downgradeResponse.downgrade);
          currentSubscription = {
            ...currentSubscription,
            ...downgradeResponse.subscription,
          };
          currentActiveSubscription =
            currentSubscription.status === "ACTIVE"
              ? currentSubscription
              : null;
        } catch (error) {
          setDowngradeStatusError(
            getApiErrorMessage(
              error,
              "Downgrade status could not be verified. Refresh and try again."
            )
          );
          setDowngradeRecord((current) =>
            current?.subscription_id === activeSubscriptionFromList.id
              ? current
              : null
          );
        }
      } else {
        setCancellationStatus(null);
        setCancellationStatusError("");
        setDowngradeRecord(null);
        setDowngradeStatusError("");
      }

      setActiveSubscription(currentActiveSubscription);
      setDisplayedSubscription(
        currentSubscription
      );
      if (currentActiveSubscription) {
        setCheckoutAttempt((attempt) =>
          attempt?.isUpgrade ? attempt : null
        );
        setPaymentNotice((notice) =>
          notice?.type === "recovery_pending" ||
          notice?.type === "recovery_unresolved" ||
          notice?.type === "pending_subscription"
            ? {
                type: "success",
                message:
                  "Your subscription is active. The backend has confirmed its current status.",
              }
            : notice
        );
      }
    } catch (error) {
      console.error("Failed to load active company subscription:", error);
      setActiveSubscription(null);
      setDisplayedSubscription(null);
      setCancellationStatus(null);
      setCancellationStatusError("");
      setDowngradeRecord(null);
      setDowngradeStatusError("");
      setSubscriptionError(
        getApiErrorMessage(
          error,
          "Your current subscription could not be verified. Plan selection is unavailable until it can be checked."
        )
      );
    } finally {
      setSubscriptionLoading(false);
      setDowngradeStatusLoading(false);
    }
  }, []);

  const refreshActiveSubscriptionUsage = useCallback(async () => {
    try {
      const latestSubscription = await getActiveCompanySubscription();
      if (
        !latestSubscription ||
        latestSubscription.id !== activeSubscription?.id
      ) {
        await loadActiveSubscription();
        return;
      }

      setActiveSubscription((current) =>
        current?.id === latestSubscription.id
          ? latestSubscription
          : current
      );
      setDisplayedSubscription((current) =>
        current?.id === latestSubscription.id
          ? { ...current, ...latestSubscription }
          : current
      );
    } catch (error) {
      console.error(
        "Failed to refresh active company subscription usage:",
        error
      );
    }
  }, [activeSubscription?.id, loadActiveSubscription]);

  useEffect(() => {
    if (!activeSubscription?.id) {
      return undefined;
    }

    let refreshInProgress = false;
    const refreshVisibleUsage = async () => {
      if (
        refreshInProgress ||
        document.visibilityState === "hidden"
      ) {
        return;
      }

      refreshInProgress = true;
      try {
        await refreshActiveSubscriptionUsage();
      } finally {
        refreshInProgress = false;
      }
    };
    const refreshWhenVisible = () => {
      if (document.visibilityState === "visible") {
        refreshVisibleUsage();
      }
    };
    const intervalId = window.setInterval(
      refreshVisibleUsage,
      30000
    );

    window.addEventListener("focus", refreshVisibleUsage);
    document.addEventListener(
      "visibilitychange",
      refreshWhenVisible
    );

    return () => {
      window.clearInterval(intervalId);
      window.removeEventListener("focus", refreshVisibleUsage);
      document.removeEventListener(
        "visibilitychange",
        refreshWhenVisible
      );
    };
  }, [
    activeSubscription?.id,
    refreshActiveSubscriptionUsage,
  ]);

  const openCancellationConfirmation = useCallback(() => {
    setCancellationRequestError("");
    setCancellationDialogOpen(true);
  }, []);

  const closeCancellationConfirmation = useCallback(() => {
    if (cancellationSubmitting) {
      return;
    }
    setCancellationRequestError("");
    setCancellationDialogOpen(false);
  }, [cancellationSubmitting]);

  const handleRequestCancellation = useCallback(async () => {
    if (
      cancellationRequestInFlightRef.current ||
      !activeSubscription ||
      activeSubscription.status !== "ACTIVE"
    ) {
      return;
    }

    setCancellationRequestError("");
    await submitSubscriptionAction({
      inFlightRef: cancellationRequestInFlightRef,
      request: () =>
        requestCompanySubscriptionCancellation(activeSubscription.id),
      validateResponse: (response) =>
        isCancellationStatusResponse(response, activeSubscription.id) &&
        response.status === "ACTIVE" &&
        response.cancellation_scheduled,
      invalidResponseMessage:
        "The cancellation response could not be verified. Refresh your subscription status.",
      onStart: () => setCancellationSubmitting(true),
      onSuccess: async (response) => {
        setCancellationStatus(response);
        setCancellationStatusError("");
        setCancellationDialogOpen(false);
        dispatchSubscriptionSuccess({
          type: "show",
          content: getSubscriptionActionSuccessContent(
            "cancellation",
            formatCancellationDate(response.effective_at)
          ),
        });
        await loadActiveSubscription();
      },
      onError: (error) => {
        setCancellationRequestError(
          getApiErrorMessage(
            error,
            "Cancellation could not be scheduled. Please refresh and try again."
          )
        );
      },
      onSettled: () => setCancellationSubmitting(false),
    });
  }, [activeSubscription, loadActiveSubscription]);

  const openReactivationConfirmation = useCallback(() => {
    setReactivationRequestError("");
    setReactivationDialogOpen(true);
  }, []);

  const closeReactivationConfirmation = useCallback(() => {
    if (reactivationSubmitting) {
      return;
    }
    setReactivationRequestError("");
    setReactivationDialogOpen(false);
  }, [reactivationSubmitting]);

  const handleRequestReactivation = useCallback(async () => {
    if (
      reactivationRequestInFlightRef.current ||
      !activeSubscription ||
      activeSubscription.status !== "ACTIVE"
    ) {
      return;
    }

    setReactivationRequestError("");
    await submitSubscriptionReactivation({
      inFlightRef: reactivationRequestInFlightRef,
      subscriptionId: activeSubscription.id,
      requestReactivation: requestCompanySubscriptionReactivation,
      onStart: () => setReactivationSubmitting(true),
      onSuccess: async (response) => {
        setCancellationStatus(response);
        setCancellationStatusError("");
        setReactivationDialogOpen(false);
        dispatchSubscriptionSuccess({
          type: "show",
          content: getSubscriptionActionSuccessContent(
            "reactivation",
            formatCancellationDate(activeSubscription.end_date),
            activeSubscription.plan_name
          ),
        });
        await loadActiveSubscription();
      },
      onError: (error) => {
        setReactivationRequestError(
          getApiErrorMessage(
            error,
            "Reactivation could not be completed. Refresh and try again."
          )
        );
      },
      onSettled: () => setReactivationSubmitting(false),
    });
  }, [activeSubscription, loadActiveSubscription]);

  const openDowngradeCancellation = useCallback(() => {
    setDowngradeCancelError("");
    setDowngradeCancelDialogOpen(true);
  }, []);

  const closeDowngradeCancellation = useCallback(() => {
    if (downgradeCancelSubmitting) {
      return;
    }
    setDowngradeCancelError("");
    setDowngradeCancelDialogOpen(false);
  }, [downgradeCancelSubmitting]);

  const handleCancelDowngrade = useCallback(async () => {
    if (
      downgradeCancelInFlightRef.current ||
      !activeSubscription ||
      activeSubscription.status !== "ACTIVE" ||
      downgradeStatusLoading ||
      downgradeStatusError ||
      !isCancellableDowngrade(
        downgradeRecord,
        activeSubscription.id
      )
    ) {
      return;
    }

    downgradeCancelInFlightRef.current = true;
    setDowngradeCancelSubmitting(true);
    setDowngradeCancelError("");

    try {
      const response = await cancelCompanySubscriptionDowngrade(
        activeSubscription.id
      );
      if (
        !isValidDowngradeMutationResponse(
          response,
          activeSubscription.id
        ) ||
        response.downgrade.status !== "CANCELLED"
      ) {
        throw new Error(
          "The cancellation response could not be verified. Refresh your subscription status."
        );
      }

      setDowngradeRecord(response.downgrade);
      setDowngradeCancelDialogOpen(false);
      setFeedback({
        type: "success",
        message:
          "The scheduled downgrade was cancelled. Your current subscription remains active.",
      });
      await loadActiveSubscription();
    } catch (error) {
      const fallback = error.response
        ? "The scheduled downgrade could not be cancelled. Refresh and try again."
        : error.message ||
          "The scheduled downgrade could not be cancelled. Refresh and try again.";
      setDowngradeCancelError(
        getApiErrorMessage(error, fallback)
      );
    } finally {
      downgradeCancelInFlightRef.current = false;
      setDowngradeCancelSubmitting(false);
    }
  }, [
    activeSubscription,
    downgradeRecord,
    downgradeStatusError,
    downgradeStatusLoading,
    loadActiveSubscription,
  ]);

  const loadPendingPaymentRecovery = useCallback(async () => {
    setRecoveryLoading(true);
    setRecoveryError("");

    try {
      const recovery = await getPendingCompanySubscriptionPayment();
      const subscription = recovery?.subscription;
      if (!recovery || !Object.prototype.hasOwnProperty.call(
        recovery,
        "subscription"
      )) {
        throw new Error("The pending payment recovery response was invalid.");
      }
      const recoveredAttempts = Array.isArray(recovery.payment_attempts)
        ? recovery.payment_attempts
        : [];
      const isCheckoutBlocked = recovery.checkout_blocked === true;
      const checkoutBlockMessage =
        typeof recovery.checkout_block_reason === "string"
          ? recovery.checkout_block_reason
          : "";
      setCheckoutBlocked(isCheckoutBlocked);
      setCheckoutBlockReason(checkoutBlockMessage);
      setPaymentAttempts(recoveredAttempts);
      setAttemptReconcileResults({});
      if (
        recovery.payment?.order_state !== "MANUAL_REVIEW" &&
        recovery.upgrade_quote?.status !== "MANUAL_REVIEW" &&
        !recoveredAttempts.some(
          (paymentAttempt) =>
            paymentAttempt.order_state === "MANUAL_REVIEW"
        )
      ) {
        setPaymentNotice((notice) =>
          notice?.type === "manual_review" ? null : notice
        );
      }
      if (isCheckoutBlocked) {
        setPaymentNotice({
          type: "manual_review",
          message:
            checkoutBlockMessage ||
            "A payment recovery case requires support review before checkout can continue.",
        });
      }

      if (
        recovery.downgrade_status === "PAYMENT_PENDING" ||
        recovery.downgrade_status === "CAPTURED" ||
        recovery.downgrade_status === "MANUAL_REVIEW"
      ) {
        if (
          !subscription ||
          !Number.isSafeInteger(subscription.id) ||
          subscription.status !== "ACTIVE"
        ) {
          throw new Error("The pending downgrade recovery data was invalid.");
        }

        const recoveredPayment = recovery.payment;
        if (
          recovery.downgrade_status === "MANUAL_REVIEW" ||
          recoveredPayment?.order_state === "MANUAL_REVIEW"
        ) {
          setCheckoutAttempt(null);
          setPaymentNotice({
            type: "manual_review",
            message:
              recoveredPayment?.recovery_reason ||
              "The downgrade payment requires support review. Do not make another payment.",
          });
          return;
        }

        let order = null;
        if (recoveredPayment?.order_state === "READY") {
          const orderError = getOrderResponseError(
            recoveredPayment.order,
            subscription.id
          );
          if (orderError) {
            throw new Error(orderError);
          }
          order = recoveredPayment.order;
        }

        const attempt = {
          plan: {
            name: "scheduled downgrade",
          },
          subscription,
          order,
          paymentId: recoveredPayment?.id,
          razorpayOrderId: recoveredPayment?.razorpay_order_id,
          isUpgrade: false,
          isDowngrade: true,
          upgradeQuote: null,
        };
        setCheckoutAttempt(attempt);

        if (
          recovery.downgrade_status === "CAPTURED" ||
          recoveredPayment?.order_state === "CAPTURED"
        ) {
          setPaymentNotice({
            type: "activation_pending",
            action: "reconcile_payment",
            message:
              "The downgrade payment was captured. The scheduled change is awaiting safe backend reconciliation; your current plan remains active.",
          });
        } else if (order) {
          setPaymentNotice({
            type: "recovery_pending",
            action: "retry_checkout",
            message:
              "Your pending downgrade payment and existing Razorpay order were restored. Continue with that order to complete payment.",
          });
        } else {
          setPaymentNotice({
            type: "recovery_unresolved",
            action: "reconcile_payment",
            message:
              "The pending downgrade payment order could not be confirmed. Check its status before taking further action.",
          });
        }
        return;
      }

      if (recovery.upgrade_quote) {
        const quote = recovery.upgrade_quote;
        const targetPlan = quote.target_plan;
        if (
          !Number.isSafeInteger(quote.subscription_id) ||
          !Number.isSafeInteger(targetPlan?.id) ||
          typeof targetPlan?.name !== "string"
        ) {
          throw new Error("The pending upgrade recovery data was invalid.");
        }

        const plan = {
          id: targetPlan.id,
          name: targetPlan.name,
          price: targetPlan.price,
          currency: targetPlan.currency,
          billing_interval: targetPlan.billing_interval,
          is_active: true,
        };
        const subscription = {
          id: quote.subscription_id,
          status: "ACTIVE",
          plan_name: quote.source_plan?.name,
        };
        let order = null;
        const recoveredPayment = recovery.payment;
        if (recoveredPayment?.order_state === "READY") {
          const orderError = getOrderResponseError(
            recoveredPayment.order,
            subscription.id
          );
          if (orderError) {
            throw new Error(orderError);
          }
          if (
            !isValidUpgradeQuote(
              recoveredPayment.order.upgrade_quote,
              plan,
              subscription.id
            ) ||
            recoveredPayment.order.upgrade_quote.id !== quote.id
          ) {
            throw new Error("The recovered upgrade quote did not match its order.");
          }
          order = recoveredPayment.order;
        }

        const attempt = {
          plan,
          subscription,
          order,
          paymentId: recoveredPayment?.id,
          razorpayOrderId: recoveredPayment?.razorpay_order_id,
          isUpgrade: true,
          upgradeQuote: quote,
        };
        setCheckoutAttempt(attempt);

        if (recoveredPayment?.order_state === "CAPTURED") {
          setPaymentNotice((notice) =>
            notice || {
              type: "activation_pending",
              action: "reconcile_payment",
              message:
                "Upgrade payment was captured. The existing plan remains in place until the backend finishes applying the upgrade.",
            }
          );
        } else if (recoveredPayment?.order_state === "MANUAL_REVIEW") {
          setPaymentNotice({
            type: "manual_review",
            message:
                recoveredPayment.recovery_reason ||
                "The upgrade payment was captured, but automatic application is not possible. Contact HireFlow support; do not make another payment.",
          });
        } else if (recoveredPayment?.order_state === "READY") {
          setPaymentNotice((notice) =>
            notice || {
              type: "recovery_pending",
              action: "reconcile_payment",
              message:
                "A pending upgrade and its existing order were restored. Check payment status before reopening checkout.",
            }
          );
        } else {
          setPaymentNotice((notice) =>
            notice || {
              type: "recovery_unresolved",
              action: "reconcile_payment",
              message:
                "The pending upgrade could not be safely matched to an order. Check its status before continuing.",
            }
          );
        }
        return;
      }

      if (recovery.payment?.order_state === "MANUAL_REVIEW") {
        setCheckoutAttempt(null);
        setPaymentNotice({
          type: "manual_review",
          message:
            recovery.payment.recovery_reason ||
            "A captured upgrade payment requires support review. Do not start another upgrade payment.",
        });
        return;
      }

      if (!subscription) {
        setCheckoutAttempt(null);
        return;
      }
      if (
        !Number.isSafeInteger(subscription.id) ||
        !Number.isSafeInteger(subscription.plan_id) ||
        subscription.status !== "PENDING"
      ) {
        throw new Error("The pending subscription recovery data was invalid.");
      }

      const plan = {
        id: subscription.plan_id,
        name: subscription.plan_name || "Subscription plan",
        price: subscription.plan_price,
        currency: subscription.plan_currency,
        billing_interval: subscription.billing_interval,
      };
      let order = null;
      const recoveredPayment = recovery.payment;
      if (recoveredPayment?.order_state === "READY") {
        const orderError = getOrderResponseError(
          recoveredPayment.order,
          subscription.id
        );
        if (orderError) {
          throw new Error(orderError);
        }
        order = recoveredPayment.order;
      }

      const attempt = {
        plan,
        subscription,
        order,
        paymentId: recoveredPayment?.id,
        razorpayOrderId: recoveredPayment?.razorpay_order_id,
        isUpgrade: false,
        upgradeQuote: null,
      };
      setCheckoutAttempt(attempt);

      if (recoveredPayment?.order_state === "UNRESOLVED") {
        setPaymentNotice((notice) =>
          notice || {
            type: "recovery_unresolved",
            action: "reconcile_payment",
            message:
              "A pending payment attempt was restored, but its order could not be confirmed yet. Check its status before continuing; a new order will not be created automatically.",
          }
        );
      } else if (recoveredPayment?.order_state === "READY") {
        setPaymentNotice((notice) =>
          notice || {
            type: "recovery_pending",
            action: "reconcile_payment",
            message:
              "A pending payment and its existing order were restored. Check payment status before reopening checkout.",
          }
        );
      } else {
        setPaymentNotice((notice) =>
          notice || {
            type: "pending_subscription",
            action: "retry_setup",
            message:
              "Your pending subscription was restored. Continue payment setup to create or recover its payment order.",
          }
        );
      }
    } catch (error) {
      console.error("Failed to recover pending company payment:", error);
      setRecoveryError(
        getApiErrorMessage(
          error,
          "Pending payment state could not be recovered. Plan selection is unavailable until it can be checked."
        )
      );
    } finally {
      setRecoveryLoading(false);
    }
  }, []);

  const refreshSubscriptionData = useCallback(async () => {
    await Promise.all([
      loadPlans(),
      loadActiveSubscription(),
      loadPendingPaymentRecovery(),
    ]);
  }, [loadActiveSubscription, loadPlans, loadPendingPaymentRecovery]);

  const handleAICreditPurchaseComplete = useCallback(async () => {
    await refreshSubscriptionData();
  }, [refreshSubscriptionData]);

  useEffect(() => {
    refreshSubscriptionData();
  }, [refreshSubscriptionData]);

  useEffect(() => {
    let cancelled = false;

    getCompanyProfile()
      .then((profile) => {
        if (!cancelled) {
          setCompanyProfile(profile);
        }
      })
      .catch((error) => {
        console.error("Failed to load company profile:", error);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  const activeSubscriptionLoaded =
    !subscriptionLoading && !subscriptionError;
  const pendingDowngrade =
    activeSubscription &&
    downgradeRecord?.subscription_id === activeSubscription.id &&
    downgradeRecord.status === "PENDING" &&
    downgradeRecord.payment_status === "SUCCESS";
  const canSelectPlans =
    activeSubscriptionLoaded &&
    !recoveryLoading &&
    !recoveryError &&
    paymentAttempts.length === 0 &&
    !checkoutBlocked &&
    checkoutAttempt === null &&
    paymentNotice?.type !== "manual_review";

  const handleSelectPlan = useCallback(
    (plan) => {
      const changeType = activeSubscription
        ? getPlanChangeType(plan.name, activeSubscription.plan_name)
        : "new";
      const downgradeStatusUnavailable =
        changeType === "downgrade" &&
        (downgradeStatusLoading || downgradeStatusError);
      if (
        !canSelectPlans ||
        plan.is_active !== true ||
        (activeSubscription && !changeType) ||
        pendingDowngrade ||
        downgradeStatusUnavailable
      ) {
        return;
      }

      setFeedback(null);
      setSelectionError("");
      setPaymentNotice(null);
      setSelectedPlan(plan);
    },
    [
      activeSubscription,
      canSelectPlans,
      downgradeStatusError,
      downgradeStatusLoading,
      pendingDowngrade,
    ]
  );

  const verifyCheckoutPayment = useCallback(
    async (payload) => {
      if (!payload || verificationInFlightRef.current) {
        return;
      }

      verificationInFlightRef.current = true;
      setPaymentBusy(true);
      setVerificationPayload(payload);
      setPaymentNotice({
        type: "verifying",
        message:
          "Checkout returned payment details. HireFlow is verifying the captured payment with the backend.",
      });

      try {
        const result = await verifyCompanySubscriptionPayment(payload);
        const responseMatchesPayment =
          result?.razorpay_order_id === payload.razorpay_order_id &&
          result?.razorpay_payment_id === payload.razorpay_payment_id;

        if (!responseMatchesPayment) {
          setVerificationPayload(null);
          setPaymentNotice({
            type: "verification_rejected",
            action: "reconcile_payment",
            message:
              "The backend response did not confirm this payment. The subscription has not been marked paid.",
          });
          await refreshSubscriptionData();
          return;
        }

        const isUpgrade =
          checkoutAttempt?.isUpgrade === true &&
          checkoutAttempt.order?.razorpay_order_id ===
            payload.razorpay_order_id;
        const isDowngrade =
          checkoutAttempt?.isDowngrade === true &&
          checkoutAttempt.order?.razorpay_order_id ===
            payload.razorpay_order_id;
        if (
          (isUpgrade && result.upgrade_status === "MANUAL_REVIEW") ||
          (isDowngrade && result.downgrade_status === "MANUAL_REVIEW")
        ) {
          setVerificationPayload(null);
          setPaymentNotice({
            type: "manual_review",
            message:
              result.recovery_reason ||
              "The payment was captured, but the plan change needs support review. Do not retry checkout.",
          });
          await refreshSubscriptionData();
          return;
        }
        if (
          result.payment_status === "SUCCESS" &&
          result.subscription_status === "ACTIVE" &&
          (!isUpgrade || result.upgrade_status === "APPLIED") &&
          (!isDowngrade ||
            ["PENDING", "APPLIED"].includes(result.downgrade_status))
        ) {
          setCheckoutAttempt(null);
          setVerificationPayload(null);
          setFeedback(null);
          setPaymentNotice({
            type: "success",
            message:
              isDowngrade
                ? "Payment was verified and your downgrade is scheduled. Your current plan stays active until the effective date."
                : isUpgrade
                  ? "Payment was verified and your subscription was upgraded."
                  : "Payment was verified by HireFlow and the subscription is active.",
          });
          await refreshSubscriptionData();
          return;
        }

        if (result.payment_status === "SUCCESS") {
          setVerificationPayload(null);
          setPaymentNotice({
            type: "activation_pending",
            action:
              isUpgrade || isDowngrade
                ? "reconcile_payment"
                : "refresh_subscription",
            message: isDowngrade
              ? "Payment was captured, but the downgrade is not yet scheduled. Your current plan remains active; retry safe reconciliation."
              : isUpgrade
                ? "Payment was captured, but the upgrade is not yet applied. Your existing plan remains active; check payment status to retry safe reconciliation."
                : "The backend recorded the payment, but the subscription is not yet active. Refresh the subscription status before taking further action.",
          });
          await refreshSubscriptionData();
          return;
        }

        setPaymentNotice({
          type: "verification_pending",
          action: "retry_verification",
          message:
            "The backend has not confirmed a captured payment yet. You can safely retry verification; do not start another checkout.",
        });
        await refreshSubscriptionData();
      } catch (error) {
        if (isCapturePendingError(error)) {
          setPaymentNotice({
            type: "capture_pending",
            action: "retry_verification",
            message:
              "The payment is authorized but has not been captured yet. The subscription remains pending. Retry verification later; no payment success is being shown.",
          });
        } else if (error.response?.status === 401) {
          setPaymentNotice({
            type: "authentication_required",
            action: "reauthenticate",
            message:
              "Your session expired before payment verification completed. Sign in again, then return to Subscription; the pending payment can be recovered from the backend.",
          });
        } else if (error.response?.status === 403) {
          setPaymentNotice({
            type: "permission_denied",
            message:
              "Your account is not permitted to verify this payment. The payment remains unconfirmed; contact your company administrator or support. Do not start another checkout.",
          });
        } else if (!error.response || error.response.status >= 500) {
          setPaymentNotice({
            type: "verification_unconfirmed",
            action: "retry_verification",
            message:
              "Payment confirmation is still unconfirmed. Your pending subscription and payment details are retained in this page. Retry verification; do not create another order.",
          });
        } else {
          setVerificationPayload(null);
          setPaymentNotice({
            type: "verification_rejected",
            action: "reconcile_payment",
            message: getApiErrorMessage(
              error,
              "The backend did not verify this payment. Check the payment status before taking another action."
            ),
          });
        }
        await refreshSubscriptionData();
      } finally {
        verificationInFlightRef.current = false;
        setPaymentBusy(false);
      }
    },
    [checkoutAttempt, refreshSubscriptionData]
  );

  const handleCheckoutDismiss = useCallback(() => {
    checkoutOpenRef.current = false;
    checkoutInstanceRef.current = null;
    if (checkoutOutcomeRef.current !== "pending") {
      return;
    }

    checkoutOutcomeRef.current = "closed";
    setSelectedPlan(null);
    setPaymentNotice({
      type: "checkout_closed",
      action: "reconcile_payment",
      message:
        "Checkout was closed before backend verification. Check the existing order's payment status before reopening checkout.",
    });
  }, []);

  const handleCheckoutFailure = useCallback((response) => {
    if (checkoutOutcomeRef.current !== "pending") {
      return;
    }

    checkoutOutcomeRef.current = "failed";
    checkoutOpenRef.current = false;
    const checkout = checkoutInstanceRef.current;
    checkoutInstanceRef.current = null;
    setSelectedPlan(null);
    const description = response?.error?.description;
    setPaymentNotice({
      type: "payment_failed",
      action: "reconcile_payment",
      message: description
        ? `Razorpay reported a payment failure: ${description} Checking the existing order will confirm whether any payment was captured.`
        : "Razorpay reported a payment failure. Check the existing order before retrying; no payment success has been recorded.",
    });
    checkout?.close();
  }, []);

  const handleCheckoutSuccess = useCallback(
    (response, order) => {
      if (checkoutOutcomeRef.current !== "pending") {
        return;
      }

      checkoutOutcomeRef.current = "verification_started";
      checkoutOpenRef.current = false;
      checkoutInstanceRef.current = null;
      setSelectedPlan(null);

      if (
        response?.razorpay_order_id !== order.razorpay_order_id ||
        typeof response?.razorpay_payment_id !== "string" ||
        typeof response?.razorpay_signature !== "string"
      ) {
        setPaymentNotice({
          type: "verification_rejected",
          action: "reconcile_payment",
          message:
            "Checkout returned incomplete or mismatched payment details. No payment success has been recorded.",
        });
        return;
      }

      const responseKey = `${response.razorpay_order_id}:${response.razorpay_payment_id}`;
      if (lastCheckoutResponseKeyRef.current === responseKey) {
        return;
      }
      lastCheckoutResponseKeyRef.current = responseKey;

      void verifyCheckoutPayment({
        razorpay_order_id: response.razorpay_order_id,
        razorpay_payment_id: response.razorpay_payment_id,
        razorpay_signature: response.razorpay_signature,
      });
    },
    [verifyCheckoutPayment]
  );

  const openRazorpayCheckout = useCallback(
    async (attempt) => {
      if (checkoutOpenRef.current) {
        return;
      }

      const RazorpayCheckout = await loadRazorpayCheckout();
      const { order, plan } = attempt;
      const checkout = new RazorpayCheckout({
        key: order.razorpay_key_id,
        amount: order.amount,
        currency: order.currency,
        name: "HireFlow",
        description: attempt.isDowngrade
          ? `Scheduled downgrade: ${plan.name}`
          : attempt.isUpgrade
            ? `Subscription upgrade: ${plan.name}`
            : `Subscription: ${plan.name}`,
        order_id: order.razorpay_order_id,
        handler: (response) => handleCheckoutSuccess(response, order),
        modal: {
          ondismiss: handleCheckoutDismiss,
        },
        theme: {
          color: "#23436B",
        },
      });

      checkout.on("payment.failed", handleCheckoutFailure);
      checkoutInstanceRef.current = checkout;
      checkoutOutcomeRef.current = "pending";
      checkoutOpenRef.current = true;
      try {
        checkout.open();
      } catch (error) {
        checkoutInstanceRef.current = null;
        checkoutOutcomeRef.current = "idle";
        checkoutOpenRef.current = false;
        throw error;
      }
      setSelectedPlan(null);
      setSelectionError("");
      setPaymentNotice({
        type: "checkout_open",
        message: attempt.isDowngrade
          ? "Complete payment in Razorpay Checkout. Your current plan remains active; the downgrade is scheduled only after HireFlow verifies the captured payment."
          : attempt.isUpgrade
            ? "Complete payment in Razorpay Checkout. Your current plan remains active until HireFlow verifies the captured payment and applies the upgrade."
            : "Complete payment in Razorpay Checkout. Your subscription will remain pending until HireFlow verifies the captured payment.",
      });
    },
    [
      handleCheckoutDismiss,
      handleCheckoutFailure,
      handleCheckoutSuccess,
    ]
  );

  const handleRequestDowngrade = useCallback(async () => {
    if (
      downgradeRequestInFlightRef.current ||
      !activeSubscription ||
      activeSubscription.status !== "ACTIVE" ||
      !selectedPlan ||
      !isLowerPlanTier(selectedPlan.name, activeSubscription.plan_name) ||
      downgradeStatusLoading ||
      downgradeStatusError ||
      (downgradeRecord?.subscription_id === activeSubscription.id &&
        downgradeRecord.status === "PENDING" &&
        downgradeRecord.payment_status === "SUCCESS")
    ) {
      return;
    }

    downgradeRequestInFlightRef.current = true;
    setDowngradeSubmitting(true);
    setPaymentBusy(true);
    setSelectionError("");

    try {
      const response = await requestCompanySubscriptionDowngrade(
        activeSubscription.id,
        selectedPlan.id
      );
      if (
        !isValidDowngradeMutationResponse(
          response,
          activeSubscription.id
        ) ||
        response.downgrade.status !== "PAYMENT_PENDING" ||
        response.downgrade.payment_status !== "PENDING" ||
        response.downgrade.target_plan.id !== selectedPlan.id ||
        response.downgrade.target_plan.name !== selectedPlan.name ||
        response.order?.payment_id !== response.downgrade.payment_id
      ) {
        throw new Error(
          "The downgrade payment response could not be verified. Check payment status before retrying."
        );
      }

      const orderError = getOrderResponseError(
        response.order,
        activeSubscription.id
      );
      if (orderError) {
        throw new Error(orderError);
      }

      const attempt = {
        plan: selectedPlan,
        subscription: activeSubscription,
        order: response.order,
        downgradeQuote: response.downgrade,
        paymentId: response.order.payment_id,
        razorpayOrderId: response.order.razorpay_order_id,
        isUpgrade: false,
        isDowngrade: true,
        upgradeQuote: null,
      };
      setCheckoutAttempt(attempt);
      setDowngradeRecord(response.downgrade);
      setDowngradeStatusError("");
      setPaymentNotice({
        type: "downgrade_payment_ready",
        message:
          "The backend prepared the payment order and confirmed the scheduled date. Review the exact server-provided amount, then confirm to open Razorpay Checkout.",
      });
    } catch (error) {
      const fallback =
        "The downgrade payment could not be prepared. Check the existing payment attempt before trying again.";
      setSelectionError(getApiErrorMessage(error, error.message || fallback));
      setPaymentNotice({
        type: "recovery_unresolved",
        action: "reconcile_payment",
        message: getApiErrorMessage(error, fallback),
      });
      await refreshSubscriptionData();
    } finally {
      downgradeRequestInFlightRef.current = false;
      setDowngradeSubmitting(false);
      setPaymentBusy(false);
    }
  }, [
    activeSubscription,
    downgradeRecord,
    downgradeStatusError,
    downgradeStatusLoading,
    refreshSubscriptionData,
    selectedPlan,
  ]);

  const retryDowngradeCheckout = useCallback(
    async (attempt) => {
      if (
        !attempt?.isDowngrade ||
        !attempt.order ||
        paymentFlowLockRef.current ||
        checkoutOpenRef.current ||
        verificationInFlightRef.current
      ) {
        return;
      }

      paymentFlowLockRef.current = true;
      setPaymentBusy(true);
      try {
        await openRazorpayCheckout(attempt);
      } catch (error) {
        setPaymentNotice({
          type: "recovery_unresolved",
          action: "retry_checkout",
          message: getApiErrorMessage(
            error,
            "The existing downgrade order is preserved, but Razorpay Checkout could not be opened. Retry the same order."
          ),
        });
      } finally {
        paymentFlowLockRef.current = false;
        setPaymentBusy(false);
      }
    },
    [openRazorpayCheckout]
  );

  const beginPayment = useCallback(
    async (plan, savedAttempt) => {
      if (
        !plan ||
        paymentFlowLockRef.current ||
        checkoutOpenRef.current ||
        verificationInFlightRef.current
      ) {
        return;
      }

      paymentFlowLockRef.current = true;
      setPaymentBusy(true);
      setSelectionError("");
      setFeedback(null);
      let stage = "Checking subscription eligibility...";
      let attempt =
        savedAttempt?.plan?.id === plan.id ? savedAttempt : null;

      try {
        setSelectionStage(stage);
        const latestActiveSubscription =
          await getActiveCompanySubscription();
        setActiveSubscription(latestActiveSubscription);
        setSubscriptionError("");

        if (latestActiveSubscription) {
          if (attempt && !attempt.isUpgrade) {
            setSelectedPlan(null);
            setPaymentNotice({
              type: "active_subscription",
              action: "refresh_subscription",
              message:
                "An active subscription now exists. Refresh the subscription status before continuing with the pending purchase.",
            });
            await refreshSubscriptionData();
            return;
          }
          if (
            !isHigherPlanTier(
              plan.name,
              latestActiveSubscription.plan_name
            )
          ) {
            throw new Error(
              "Only a higher-tier plan can be selected for an upgrade."
            );
          }
          if (
            attempt?.isUpgrade &&
            attempt.subscription?.id !== latestActiveSubscription.id
          ) {
            throw new Error(
              "The active subscription changed. Refresh the page before continuing."
            );
          }

          if (!attempt?.upgradeQuote) {
            stage = "Calculating the upgrade amount...";
            setSelectionStage(stage);
            const upgradeQuote =
              await getCompanySubscriptionUpgradeQuote(plan.id);
            if (
              !isValidUpgradeQuote(
                upgradeQuote,
                plan,
                latestActiveSubscription.id,
                true
              )
            ) {
              throw new Error(
                "The server did not return a valid upgrade quote. No payment order was created."
              );
            }
            attempt = {
              plan,
              subscription: latestActiveSubscription,
              order: null,
              isUpgrade: true,
              upgradeQuote,
              upgradeQuoteToken: upgradeQuote.quote_token,
            };
            setCheckoutAttempt(attempt);
            setPaymentNotice({
              type: "upgrade_quote_ready",
              action: "retry_checkout",
              message:
                "Review the server-calculated upgrade amount. Confirm again to create or recover its payment order and open Razorpay Checkout.",
            });
            return;
          }

          if (!attempt.order) {
            stage = "Preparing the existing upgrade order...";
            setSelectionStage(stage);
            const order = await createCompanySubscriptionOrder(
              plan.id,
              true,
              attempt.upgradeQuoteToken
            );
            const orderError = getOrderResponseError(
              order,
              latestActiveSubscription.id
            );
            if (orderError) {
              throw new Error(orderError);
            }
            if (
              !isValidUpgradeQuote(
                order.upgrade_quote,
                plan,
                latestActiveSubscription.id
              )
            ) {
              throw new Error(
                "The server did not return a valid upgrade quote. No checkout was started."
              );
            }
            const previousQuote = attempt.upgradeQuote;
            const refreshedQuote = order.upgrade_quote;
            if (
              Number(previousQuote.upgrade_amount) !==
                Number(refreshedQuote.upgrade_amount) ||
              Number(previousQuote.unused_value_credit) !==
                Number(refreshedQuote.unused_value_credit)
            ) {
              attempt = {
                ...attempt,
                order,
                upgradeQuote: refreshedQuote,
              };
              setCheckoutAttempt(attempt);
              setSelectionError(
                "The upgrade quote changed. Review the updated amount before continuing."
              );
              return;
            }
            attempt = {
              ...attempt,
              order,
              upgradeQuote: refreshedQuote,
              upgradeQuoteToken: null,
            };
            setCheckoutAttempt(attempt);
          }
        } else if (attempt?.isUpgrade) {
          setSelectedPlan(null);
          setPaymentNotice({
            type: "active_subscription",
            action: "reconcile_payment",
            message:
              "The active subscription could not be confirmed. The existing upgrade attempt is preserved; check its status before continuing.",
          });
          await refreshSubscriptionData();
          return;
        }

        if (!latestActiveSubscription && !attempt?.subscription) {
          stage = "Creating pending subscription...";
          setSelectionStage(stage);
          const subscription = await createCompanySubscription(plan.id);
          if (
            !Number.isSafeInteger(subscription?.id) ||
            subscription.status !== "PENDING"
          ) {
            throw new Error(
              "The backend did not return a pending subscription."
            );
          }
          attempt = {
            plan,
            subscription,
            order: null,
            isUpgrade: false,
            upgradeQuote: null,
          };
          setCheckoutAttempt(attempt);
        }

        if (!latestActiveSubscription && !attempt.order) {
          stage = "Creating secure payment order...";
          setSelectionStage(stage);
          const order = await createCompanySubscriptionOrder(
            plan.id,
            false
          );
          const orderError = getOrderResponseError(
            order,
            attempt.subscription.id
          );
          if (orderError) {
            throw new Error(orderError);
          }
          attempt = {
            ...attempt,
            order,
          };
          setCheckoutAttempt(attempt);
        }

        stage = "Loading secure checkout...";
        setSelectionStage(stage);
        await openRazorpayCheckout(attempt);
      } catch (error) {
        const fallback =
          stage === "Loading secure checkout..."
            ? "Razorpay Checkout could not be loaded. Your pending subscription and order are preserved; retrying will reuse the same order."
            : stage === "Creating secure payment order..."
              ? "A payment order could not be created. Your pending subscription is preserved; retry payment setup before selecting another plan."
              : "The pending subscription could not be prepared for payment. Please retry.";
        const message = error.response
          ? getApiErrorMessage(error, fallback)
          : error.message || fallback;

        setSelectionError(message);
        const statusCode = error.response?.status;
        const errorCode = error.response?.data?.code;
        if (
          statusCode === 409 &&
          message.toLowerCase().includes("upgrade quote expired") &&
          attempt?.isUpgrade &&
          !attempt.order
        ) {
          try {
            const refreshedQuote =
              await getCompanySubscriptionUpgradeQuote(plan.id);
            if (
              !isValidUpgradeQuote(
                refreshedQuote,
                plan,
                attempt.subscription.id,
                true
              )
            ) {
              setSelectionError(
                "The refreshed upgrade quote was invalid. No payment order was created."
              );
            } else {
              setCheckoutAttempt({
                ...attempt,
                upgradeQuote: refreshedQuote,
                upgradeQuoteToken: refreshedQuote.quote_token,
              });
              setSelectionError(
                "The previous quote expired. Review the refreshed amount and confirm again."
              );
              setPaymentNotice({
                type: "upgrade_quote_ready",
                action: "retry_checkout",
                message:
                  "Review the refreshed upgrade amount before continuing.",
              });
            }
          } catch (quoteError) {
            setSelectionError(
              getApiErrorMessage(
                quoteError,
                "The upgrade quote expired and could not be refreshed. Please retry."
              )
            );
          }
          return;
        } else if (statusCode === 401) {
          setSelectedPlan(null);
          setPaymentNotice({
              type: "authentication_required",
              action: "reauthenticate",
              message:
                "Your session expired while preparing payment. Sign in again, then return to Subscription to recover the pending attempt.",
          });
        } else if (statusCode === 403) {
          setSelectedPlan(null);
          setPaymentNotice({
              type: "permission_denied",
              message:
                "Your account is not permitted to prepare this payment. The pending state is retained; contact your company administrator or support.",
          });
        } else if (errorCode === "order_creation_unresolved") {
          setSelectedPlan(null);
          setPaymentNotice({
              type: "recovery_unresolved",
              action: "reconcile_payment",
              message:
                "The provider order result is uncertain. Check the existing attempt; a new order will not be created automatically.",
          });
        } else if (
          stage === "Creating secure payment order..." &&
          (!error.response || statusCode >= 500)
        ) {
          setSelectedPlan(null);
          setPaymentNotice({
              type: "recovery_unresolved",
              action: "reconcile_payment",
              message:
                "The order request could not be confirmed. Check the persisted payment attempt before retrying; no second order will be created automatically.",
          });
        } else {
          setPaymentNotice({
              type: "setup_error",
              action: attempt?.order ? "retry_checkout" : "retry_setup",
              message,
          });
        }
        await refreshSubscriptionData();
      } finally {
        paymentFlowLockRef.current = false;
        setPaymentBusy(false);
        setSelectionStage("");
      }
    },
    [openRazorpayCheckout, refreshSubscriptionData]
  );

  const handleConfirmSelection = useCallback(() => {
    const hasMatchingAttempt =
      checkoutAttempt?.plan?.id === selectedPlan?.id;
    const hasReusableDowngrade =
      checkoutAttempt?.isDowngrade === true && hasMatchingAttempt;
    const changeType = activeSubscription
      ? getPlanChangeType(selectedPlan?.name, activeSubscription.plan_name)
      : checkoutAttempt?.isUpgrade && hasMatchingAttempt
        ? "upgrade"
        : "new";
    if (checkoutBlocked) {
      setSelectionError(
        checkoutBlockReason ||
          "A payment recovery case requires support review before checkout."
      );
      return;
    }
    if (
      changeType === "downgrade" &&
      selectedPlan &&
      !paymentBusy &&
      !downgradeSubmitting
    ) {
      if (
        (!canSelectPlans && !hasReusableDowngrade) ||
        pendingDowngrade ||
        downgradeStatusLoading ||
        downgradeStatusError
      ) {
        setSelectionError(
          "Downgrade status must be verified and no other downgrade may be pending."
        );
        return;
      }
      if (hasReusableDowngrade) {
        void retryDowngradeCheckout(checkoutAttempt);
      } else {
        void handleRequestDowngrade();
      }
      return;
    }
    if (
      !selectedPlan ||
      paymentBusy ||
      downgradeSubmitting ||
      (activeSubscription && changeType !== "upgrade") ||
      (!canSelectPlans && !hasMatchingAttempt)
    ) {
      return;
    }
    void beginPayment(selectedPlan, checkoutAttempt);
  }, [
    activeSubscription,
    downgradeSubmitting,
    downgradeStatusError,
    downgradeStatusLoading,
    handleRequestDowngrade,
    retryDowngradeCheckout,
    pendingDowngrade,
    beginPayment,
    canSelectPlans,
    checkoutBlockReason,
    checkoutBlocked,
    checkoutAttempt,
    paymentBusy,
    selectedPlan,
  ]);

  const handleCloseSelection = () => {
    if (paymentBusy || downgradeSubmitting) {
      return;
    }
    setSelectedPlan(null);
    setSelectionError("");
    if (!checkoutAttempt) {
      setPaymentNotice(null);
    }
  };

  const handleRetryCheckout = useCallback(() => {
    if (checkoutAttempt) {
      if (checkoutAttempt.isDowngrade) {
        void retryDowngradeCheckout(checkoutAttempt);
      } else if (checkoutAttempt.isUpgrade) {
        setSelectedPlan(checkoutAttempt.plan);
        setSelectionError("");
        return;
      }
      void beginPayment(checkoutAttempt.plan, checkoutAttempt);
    }
  }, [beginPayment, checkoutAttempt, retryDowngradeCheckout]);

  const handleRetryVerification = useCallback(() => {
    if (verificationPayload) {
      void verifyCheckoutPayment(verificationPayload);
    }
  }, [verificationPayload, verifyCheckoutPayment]);

  const handleReconcilePayment = useCallback(async () => {
    if (reconciliationInFlightRef.current || paymentBusy) {
      return;
    }

    reconciliationInFlightRef.current = true;
    setPaymentBusy(true);
    try {
      const result = await reconcileCompanySubscriptionPayment({
        payment_id:
          checkoutAttempt?.paymentId ||
          checkoutAttempt?.order?.payment_id,
        razorpay_order_id:
          checkoutAttempt?.razorpayOrderId ||
          checkoutAttempt?.order?.razorpay_order_id,
      });
      if (result?.order && checkoutAttempt) {
        setCheckoutAttempt({
          ...checkoutAttempt,
          order: result.order,
        });
      }

      if (
        result?.result === "processed" &&
        result.payment_status === "SUCCESS" &&
        result.subscription_status === "ACTIVE" &&
        (!checkoutAttempt?.isUpgrade ||
          result.upgrade_status === "APPLIED") &&
        (!checkoutAttempt?.isDowngrade ||
          ["PENDING", "APPLIED"].includes(result.downgrade_status))
      ) {
        setCheckoutAttempt(null);
        setVerificationPayload(null);
        setPaymentNotice({
          type: "success",
          message:
            checkoutAttempt?.isDowngrade
              ? "The backend verified payment and scheduled the downgrade. Your current plan remains active until the effective date."
              : checkoutAttempt?.isUpgrade
                ? "The backend confirmed payment and applied your plan upgrade."
                : "The backend confirmed a captured payment and activated your subscription.",
        });
      } else if (
        result?.result === "activation_pending" ||
        (checkoutAttempt?.isUpgrade &&
          result?.upgrade_status === "CAPTURED") ||
        (checkoutAttempt?.isDowngrade &&
          result?.downgrade_status === "CAPTURED")
      ) {
        setPaymentNotice({
          type: "activation_pending",
          action: "reconcile_payment",
          message:
            checkoutAttempt?.isDowngrade
              ? "Payment is captured, but the downgrade is not yet scheduled. Your current plan remains active; check again to safely reconcile it."
              : "Payment is captured, but the upgrade is not yet applied. Your existing plan remains active; check again to safely reconcile the upgrade.",
        });
      } else if (result?.result === "failed") {
        setCheckoutAttempt(null);
        setVerificationPayload(null);
        setPaymentNotice({
          type: "payment_failed",
          message:
            checkoutAttempt?.isDowngrade
              ? "Razorpay confirmed that the downgrade payment failed. No downgrade was scheduled and your current plan remains active."
              : "Razorpay confirmed that the upgrade payment failed. Your existing subscription and its resources remain unchanged.",
        });
      } else if (result?.result === "manual_review") {
        setPaymentNotice({
          type: "manual_review",
          message:
            result.recovery_reason ||
            "The captured payment needs support review. Do not make another payment.",
        });
      } else if (result?.result === "authorized") {
        setPaymentNotice({
          type: "capture_pending",
          action: "reconcile_payment",
          message:
            "Razorpay reports an authorized payment, but it is not captured. The subscription remains pending; check again after capture.",
        });
      } else if (result?.result === "pending") {
        setPaymentNotice({
          type: "payment_pending",
          action: result.order ? "retry_checkout" : "reconcile_payment",
          message: result.order
            ? "The backend found no captured payment for the existing order. You can reopen that same order."
            : "The payment attempt is still unresolved. Check status again before continuing.",
        });
      } else if (
        result?.result === "none" &&
        result.subscription_status === "PENDING"
      ) {
        setPaymentNotice({
          type: "pending_subscription",
          action: "retry_setup",
          message:
            "The pending subscription has no payment attempt yet. Continue setup to create or recover its order.",
        });
      } else if (result?.result === "none") {
        setPaymentNotice({
          type: "recovery_pending",
          action: "refresh_subscription",
          message:
            "No pending payment attempt was found. Refresh the subscription status before taking further action.",
        });
      } else {
        setPaymentNotice({
          type: "recovery_unresolved",
          action: "reconcile_payment",
          message:
            "The existing payment attempt could not be safely resolved. No new order was created; check again or contact support.",
        });
      }
      await refreshSubscriptionData();
    } catch (error) {
      if (error.response?.status === 401) {
        setPaymentNotice({
          type: "authentication_required",
          action: "reauthenticate",
          message:
            "Your session expired while checking payment status. Sign in again and return to Subscription to recover the pending payment.",
        });
      } else if (error.response?.status === 403) {
        setPaymentNotice({
          type: "permission_denied",
          message:
            "Your account is not permitted to check this payment. The payment remains unconfirmed; contact your company administrator or support.",
        });
      } else if (!error.response || error.response.status >= 500) {
        setPaymentNotice({
          type: "recovery_unresolved",
          action: "reconcile_payment",
          message:
            "Payment status could not be confirmed because the backend or network is unavailable. The existing attempt is retained; check again later.",
        });
      } else {
        setPaymentNotice({
          type: "recovery_unresolved",
          action: "reconcile_payment",
          message: getApiErrorMessage(
            error,
            "The existing payment attempt could not be safely resolved."
          ),
        });
      }
      await refreshSubscriptionData();
    } finally {
      reconciliationInFlightRef.current = false;
      setPaymentBusy(false);
    }
  }, [checkoutAttempt, paymentBusy, refreshSubscriptionData]);

  const handleReconcileAdditionalAttempt = useCallback(
    async (attempt) => {
      const attemptKey = [
        attempt.recovery_id || "",
        attempt.payment_id,
        attempt.razorpay_payment_id || attempt.razorpay_order_id || "",
      ].join(":");
      if (
        reconciliationInFlightRef.current ||
        paymentBusy ||
        !Number.isSafeInteger(attempt.payment_id)
      ) {
        return;
      }

      reconciliationInFlightRef.current = true;
      setAttemptReconcileBusyId(attemptKey);
      setPaymentBusy(true);
      try {
        const identity = attempt.recovery_id
          ? { recovery_id: attempt.recovery_id }
          : { payment_id: attempt.payment_id };
        if (!attempt.recovery_id && attempt.razorpay_order_id) {
          identity.razorpay_order_id = attempt.razorpay_order_id;
        }
        const result = await reconcileCompanySubscriptionPayment(identity);
        await refreshSubscriptionData();
        setAttemptReconcileResults((previous) => ({
          ...previous,
          [attemptKey]: {
            result: result?.result || "unresolved",
            message:
              result?.recovery_reason ||
              `Payment check result: ${result?.result || "unresolved"}.`,
          },
        }));
      } catch (error) {
        setAttemptReconcileResults((previous) => ({
          ...previous,
          [attemptKey]: {
            result: "unresolved",
            message: getApiErrorMessage(
              error,
              "This payment attempt could not be reconciled."
            ),
          },
        }));
      } finally {
        reconciliationInFlightRef.current = false;
        setAttemptReconcileBusyId(null);
        setPaymentBusy(false);
      }
    },
    [paymentBusy, refreshSubscriptionData]
  );

  const handleReauthenticate = useCallback(() => {
    window.location.assign("/login");
  }, []);

  const currentPlanName = activeSubscription?.plan_name;
  const currentBillingInterval = activeSubscription?.billing_interval;
  const selectedPlanChangeType = selectedPlan
    ? activeSubscription
      ? getPlanChangeType(selectedPlan.name, activeSubscription.plan_name)
      : checkoutAttempt?.isUpgrade &&
          checkoutAttempt.plan?.id === selectedPlan.id
        ? "upgrade"
        : "new"
    : null;

  return (
    <CompanyDashboardLayout
      title="Subscription"
      subtitle="Review your current subscription and available plans."
      companyProfile={companyProfile}
    >
      <div className="space-y-7">
        <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <div className="inline-flex items-center rounded-full border border-primary/20 bg-primary/5 px-3.5 py-1.5">
              <span className="text-sm font-medium text-primary">
                Company Subscription
              </span>
            </div>
            <h1 className="mt-3 text-3xl font-bold tracking-tight text-text sm:text-4xl">
              Plans &amp; subscription
            </h1>
            <p className="mt-1.5 max-w-2xl text-base leading-7 text-text-secondary">
              Review your current plan or choose an available subscription.
            </p>
          </div>
          <button
            type="button"
            onClick={refreshSubscriptionData}
            disabled={
              plansLoading ||
              subscriptionLoading ||
              recoveryLoading ||
              downgradeStatusLoading ||
              downgradeSubmitting ||
              downgradeCancelSubmitting ||
              paymentBusy
            }
            className="inline-flex min-h-11 shrink-0 items-center justify-center gap-2 rounded-xl border border-border bg-surface px-4 py-2.5 text-sm font-semibold text-primary transition hover:bg-background disabled:cursor-not-allowed disabled:opacity-60"
          >
            <RefreshCw
              aria-hidden="true"
              className={
                plansLoading ||
                subscriptionLoading ||
                recoveryLoading ||
                downgradeStatusLoading ||
                downgradeSubmitting ||
                downgradeCancelSubmitting ||
                paymentBusy
                  ? "animate-spin"
                  : ""
              }
              size={17}
            />
            Refresh
          </button>
        </header>

        <section
          aria-labelledby="available-plans-heading"
          className="space-y-5"
        >
          <div>
            <h2
              id="available-plans-heading"
              className="text-xl font-bold text-text"
            >
              Available plans
            </h2>
            <p className="mt-1 text-sm text-text-secondary">
              Plan details and limits are provided by HireFlow.
            </p>
          </div>

          {plansLoading ? (
            <div
              aria-live="polite"
              className="flex min-h-56 flex-col items-center justify-center rounded-2xl border border-border bg-surface px-6 text-center shadow-sm"
            >
              <div className="h-9 w-9 animate-spin rounded-full border-4 border-primary/20 border-t-primary" />
              <p className="mt-4 text-sm font-medium text-text-secondary">
                Loading available plans...
              </p>
            </div>
          ) : plansError ? (
            <div
              role="alert"
              className="rounded-2xl border border-error/20 bg-surface p-6 shadow-sm"
            >
              <p className="text-sm leading-6 text-text-secondary">
                {plansError}
              </p>
              <button
                type="button"
                onClick={loadPlans}
                className="mt-4 inline-flex min-h-10 items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition hover:bg-primary-hover"
              >
                Retry plans
              </button>
            </div>
          ) : plans.length === 0 ? (
            <div className="flex min-h-56 flex-col items-center justify-center rounded-2xl border border-border bg-surface px-6 text-center shadow-sm">
              <h3 className="text-base font-semibold text-text">
                No plans are available right now
              </h3>
              <p className="mt-1 max-w-md text-sm leading-6 text-text-secondary">
                Please check again later.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-3">
              {plans.map((plan) => {
                const isCurrentPlan =
                  Boolean(activeSubscription) &&
                  plan.name === currentPlanName &&
                  plan.billing_interval === currentBillingInterval;
                const changeType = activeSubscription
                  ? getPlanChangeType(plan.name, activeSubscription.plan_name)
                  : null;
                const canSelectPlan =
                  canSelectPlans &&
                  !pendingDowngrade &&
                  (!activeSubscription ||
                    changeType === "upgrade" ||
                    (changeType === "downgrade" &&
                      !downgradeStatusLoading &&
                      !downgradeStatusError));

                return (
                  <SubscriptionPlanCard
                    key={plan.id}
                    plan={plan}
                    isCurrentPlan={isCurrentPlan}
                    canSelect={canSelectPlan}
                    actionLabel={
                      !activeSubscription
                        ? "Select Plan"
                        : changeType === "downgrade"
                          ? "Pay & Schedule Downgrade"
                          : "Upgrade Plan"
                    }
                    onSelect={handleSelectPlan}
                  />
                );
              })}
            </div>
          )}
        </section>

        {feedback && (
          <div
            role={feedback.type === "success" ? "status" : "alert"}
            className={`flex items-start gap-3 rounded-xl border px-4 py-3 text-sm leading-6 ${
              feedback.type === "success"
                ? "border-success/20 bg-success/5 text-success"
                : "border-primary/20 bg-primary/5 text-primary"
            }`}
          >
            {feedback.type === "success" ? (
              <CheckCircle2
                aria-hidden="true"
                className="mt-0.5 shrink-0"
                size={19}
              />
            ) : (
              <Info
                aria-hidden="true"
                className="mt-0.5 shrink-0"
                size={19}
              />
            )}
            {feedback.message}
          </div>
        )}

        {subscriptionError && (
          <div
            role="alert"
            className="flex items-start gap-3 rounded-xl border border-error/20 bg-error/5 px-4 py-3 text-sm leading-6 text-error"
          >
            <AlertCircle
              aria-hidden="true"
              className="mt-0.5 shrink-0"
              size={19}
            />
            Plan selection is unavailable until your current subscription can
            be verified. Use the retry option below.
          </div>
        )}

        {recoveryLoading && (
          <p className="text-sm text-text-secondary" aria-live="polite">
            Checking for a pending payment before enabling plan selection.
          </p>
        )}

        {recoveryError && (
          <div
            role="alert"
            className="rounded-xl border border-error/20 bg-error/5 px-4 py-4 text-sm leading-6 text-error"
          >
            <p>{recoveryError}</p>
            <button
              type="button"
              onClick={loadPendingPaymentRecovery}
              disabled={recoveryLoading || paymentBusy}
              className="mt-3 inline-flex min-h-10 items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-60"
            >
              Retry payment recovery
            </button>
          </div>
        )}

        {!selectedPlan && paymentNotice && (
          <SubscriptionPaymentStatus
            notice={paymentNotice}
            attempt={checkoutAttempt}
            busy={paymentBusy}
            onRetryCheckout={handleRetryCheckout}
            onRetryVerification={handleRetryVerification}
            onReconcilePayment={handleReconcilePayment}
            additionalAttempts={paymentAttempts}
            attemptReconcileResults={attemptReconcileResults}
            attemptReconcileBusyId={attemptReconcileBusyId}
            onReconcileAttempt={handleReconcileAdditionalAttempt}
            onReauthenticate={handleReauthenticate}
            onRefreshSubscription={refreshSubscriptionData}
          />
        )}

        <ConfirmActionDialog
          open={cancellationDialogOpen}
          title="Schedule subscription cancellation?"
          message={`Cancellation will take effect on ${formatCancellationDate(
            activeSubscription?.end_date
          )}. Your subscription will remain ACTIVE, and access and benefits will continue until then. No automatic refund will be issued.`}
          confirmLabel="Schedule cancellation"
          cancelLabel="Keep subscription"
          loading={cancellationSubmitting}
          loadingLabel="Scheduling..."
          error={cancellationRequestError}
          confirmButtonClassName="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-primary-hover disabled:opacity-60"
          onConfirm={handleRequestCancellation}
          onCancel={closeCancellationConfirmation}
        />

        {
          <ConfirmActionDialog
            open={reactivationDialogOpen}
            title="Reactivate subscription?"
            message={`This reverses the scheduled cancellation. Your existing plan and expiry date of ${formatCancellationDate(
              activeSubscription?.end_date
            )} will remain unchanged. No new payment will be created.`}
            confirmLabel="Reactivate subscription"
            cancelLabel="Keep scheduled cancellation"
            loading={reactivationSubmitting}
            loadingLabel="Reactivating..."
            error={reactivationRequestError}
            confirmButtonClassName="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-primary-hover disabled:opacity-60"
            onConfirm={handleRequestReactivation}
            onCancel={closeReactivationConfirmation}
          />
        }

        {
          <SubscriptionActionSuccessDialog
            success={subscriptionSuccess}
            onDone={() =>
              dispatchSubscriptionSuccess({ type: "dismiss" })
            }
          />
        }

        <ConfirmActionDialog
          open={downgradeCancelDialogOpen}
          title="Cancel scheduled downgrade?"
          message={`This cancels only the scheduled plan change effective ${formatDowngradeDate(
            downgradeRecord?.effective_at
          )}. Your current subscription remains active under its existing plan. This does not cancel your subscription.`}
          confirmLabel="Cancel downgrade"
          cancelLabel="Keep downgrade"
          loading={downgradeCancelSubmitting}
          loadingLabel="Cancelling..."
          error={downgradeCancelError}
          confirmButtonClassName="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-primary-hover disabled:opacity-60"
          onConfirm={handleCancelDowngrade}
          onCancel={closeDowngradeCancellation}
        />

        {subscriptionLoading && (
          <p className="text-sm text-text-secondary" aria-live="polite">
            Checking subscription eligibility before enabling plan selection.
          </p>
        )}

        <AICreditPurchasePanel
          onPurchaseComplete={handleAICreditPurchaseComplete}
        />

        <CurrentSubscriptionCard
          subscription={displayedSubscription}
          loading={subscriptionLoading}
          error={subscriptionError}
          onRetry={loadActiveSubscription}
          cancellationStatus={cancellationStatus}
          cancellationStatusError={cancellationStatusError}
          cancellationSubmitting={cancellationSubmitting}
          onRequestCancellation={openCancellationConfirmation}
          reactivationSubmitting={reactivationSubmitting}
          onRequestReactivation={openReactivationConfirmation}
          downgrade={downgradeRecord}
          downgradeStatusLoading={downgradeStatusLoading}
          downgradeStatusError={downgradeStatusError}
          downgradeCancellationSubmitting={downgradeCancelSubmitting}
          onCancelDowngrade={openDowngradeCancellation}
        />

        {activeSubscription && (
          <div className="rounded-xl border border-primary/20 bg-primary/5 px-4 py-3 text-sm leading-6 text-text-secondary">
            {pendingDowngrade
              ? `Your ${activeSubscription.plan_name} subscription remains active until ${formatDowngradeDate(
                  pendingDowngrade.effective_at
                )}. The first target-plan period has been prepaid, and the downgrade cannot be cancelled.`
              : "Your active subscription remains in place while an upgrade is pending. Select an available higher-tier plan to view its server-calculated upgrade amount."}
          </div>
        )}
      </div>

      <PlanSelectionConfirmation
        plan={selectedPlan}
        currentSubscription={
          activeSubscription ||
          (checkoutAttempt?.isUpgrade ? checkoutAttempt.subscription : null)
        }
        upgradeQuote={
          checkoutAttempt?.isUpgrade &&
          checkoutAttempt.plan?.id === selectedPlan?.id
            ? checkoutAttempt.upgradeQuote
            : null
        }
        downgradeQuote={
          checkoutAttempt?.isDowngrade &&
          checkoutAttempt.plan?.id === selectedPlan?.id
            ? checkoutAttempt.downgradeQuote
            : null
        }
        changeType={selectedPlanChangeType}
        error={selectionError}
        submitting={
          selectedPlanChangeType === "downgrade"
            ? downgradeSubmitting
            : paymentBusy
        }
        submittingText={
          selectedPlanChangeType === "downgrade"
            ? "Preparing secure payment..."
            : selectionStage
        }
        confirmText={
          selectedPlanChangeType === "downgrade"
            ? checkoutAttempt?.isDowngrade &&
              checkoutAttempt.plan?.id === selectedPlan?.id
              ? "Pay and schedule downgrade"
              : "Review payment amount"
            : checkoutAttempt?.plan?.id === selectedPlan?.id
            ? checkoutAttempt?.isUpgrade && !checkoutAttempt?.upgradeQuote
              ? "Calculate upgrade amount"
              : checkoutAttempt?.order
                ? checkoutAttempt?.isUpgrade
                  ? "Continue to checkout"
                  : "Retry checkout"
                : checkoutAttempt?.isUpgrade
                    ? "Continue to checkout"
                  : "Retry payment setup"
            : activeSubscription
              ? "Calculate upgrade amount"
              : "Continue to checkout"
        }
        onCancel={handleCloseSelection}
        onConfirm={handleConfirmSelection}
      />
    </CompanyDashboardLayout>
  );
}

export default CompanySubscriptionPlans;
