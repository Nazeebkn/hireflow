import api from "../api";
import { requestCompanySubscriptionInvoice } from "./subscriptionInvoiceDownload";

const COMPANY_PLANS_ENDPOINT = "/subscription/company/plans/";
const COMPANY_SUBSCRIPTIONS_ENDPOINT = "/subscription/company/subscriptions/";
const ACTIVE_SUBSCRIPTION_ENDPOINT =
  `${COMPANY_SUBSCRIPTIONS_ENDPOINT}active/`;
const getCompanySubscriptionCancellationEndpoint = (subscriptionId) =>
  `/company/subscriptions/${subscriptionId}/cancellation/`;
const getCompanySubscriptionReactivationEndpoint = (subscriptionId) =>
  `/company/subscriptions/${subscriptionId}/reactivation/`;
const getCompanySubscriptionDowngradeEndpoint = (subscriptionId) =>
  `/company/subscriptions/${subscriptionId}/downgrade/`;
const getCompanySubscriptionDowngradeCancellationEndpoint = (
  subscriptionId
) => `/company/subscriptions/${subscriptionId}/downgrade/cancel/`;
const COMPANY_SUBSCRIPTION_ORDER_ENDPOINT =
  "/company/subscriptions/orders/";
const COMPANY_SUBSCRIPTION_UPGRADE_QUOTES_ENDPOINT =
  "/company/subscriptions/upgrade-quotes/";
const COMPANY_SUBSCRIPTION_RENEWAL_ORDER_ENDPOINT =
  "/company/subscriptions/renewals/orders/";
const COMPANY_SUBSCRIPTION_PAYMENT_RECONCILE_ENDPOINT =
  "/company/subscriptions/payments/reconcile/";
const COMPANY_SUBSCRIPTION_PAYMENT_VERIFY_ENDPOINT =
  "/company/subscriptions/payments/verify/";
const COMPANY_AI_CREDIT_PACKS_ENDPOINT = "/company/ai-credit-packs/";
const COMPANY_SUBSCRIPTION_PAYMENT_HISTORY_ENDPOINT =
  "/company/subscriptions/payments/history/";
const RAZORPAY_CHECKOUT_SCRIPT_URL =
  "https://checkout.razorpay.com/v1/checkout.js";
const RAZORPAY_CHECKOUT_LOAD_TIMEOUT_MS = 15000;
let razorpayCheckoutScriptPromise = null;
const NO_ACTIVE_SUBSCRIPTION_DETAIL = "No active subscription found.";

export const getCompanySubscriptionPlans = async () => {
  const response = await api.get(COMPANY_PLANS_ENDPOINT);
  return response.data;
};

export const getActiveCompanySubscription = async () => {
  try {
    const response = await api.get(ACTIVE_SUBSCRIPTION_ENDPOINT);
    return response.data;
  } catch (error) {
    if (
      error.response?.status === 404 &&
      error.response?.data?.detail === NO_ACTIVE_SUBSCRIPTION_DETAIL
    ) {
      return null;
    }

    throw error;
  }
};

export const getCompanySubscriptions = async () => {
  const response = await api.get(COMPANY_SUBSCRIPTIONS_ENDPOINT);
  return response.data;
};

export const getCompanySubscriptionAccess = async () => {
  const subscriptions = await getCompanySubscriptions();
  if (!Array.isArray(subscriptions)) {
    throw new Error("The company subscriptions response was invalid.");
  }

  const activeSubscription = subscriptions.find(
    (subscription) => subscription?.status === "ACTIVE"
  );
  if (activeSubscription) {
    if (!activeSubscription.end_date) {
      return {
        eligible: true,
        status: "ACTIVE",
        subscription: activeSubscription,
      };
    }

    const endTime = Date.parse(activeSubscription.end_date);
    if (!Number.isFinite(endTime)) {
      return {
        eligible: false,
        status: "UNVERIFIED",
        subscription: activeSubscription,
      };
    }

    if (endTime > Date.now()) {
      return {
        eligible: true,
        status: "ACTIVE",
        subscription: activeSubscription,
      };
    }

    return {
      eligible: false,
      status: "EXPIRED",
      subscription: activeSubscription,
    };
  }

  return {
    eligible: false,
    status: subscriptions[0]?.status || "NONE",
    subscription: subscriptions[0] || null,
  };
};

export const getCompanySubscriptionAccessMessage = (access) => {
  if (access?.status === "EXPIRED") {
    return "Your subscription has expired. An active subscription is required to create or publish jobs.";
  }

  if (access?.status === "UNVERIFIED") {
    return "Your subscription could not be verified. Job creation and publishing are unavailable until it can be checked.";
  }

  return "An active subscription is required to create or publish jobs.";
};

export const getCompanySubscriptionCancellation = async (subscriptionId) => {
  const response = await api.get(
    getCompanySubscriptionCancellationEndpoint(subscriptionId)
  );
  return response.data;
};

export const requestCompanySubscriptionCancellation = async (
  subscriptionId
) => {
  const response = await api.post(
    getCompanySubscriptionCancellationEndpoint(subscriptionId)
  );
  return response.data;
};

export const requestCompanySubscriptionReactivation = async (
  subscriptionId
) => {
  const response = await api.post(
    getCompanySubscriptionReactivationEndpoint(subscriptionId)
  );
  return response.data;
};

export const getCompanySubscriptionDowngrade = async (subscriptionId) => {
  const response = await api.get(
    getCompanySubscriptionDowngradeEndpoint(subscriptionId)
  );
  return response.data;
};

export const requestCompanySubscriptionDowngrade = async (
  subscriptionId,
  planId
) => {
  const response = await api.post(
    getCompanySubscriptionDowngradeEndpoint(subscriptionId),
    { plan_id: planId }
  );
  return response.data;
};

export const cancelCompanySubscriptionDowngrade = async (
  subscriptionId
) => {
  const response = await api.post(
    getCompanySubscriptionDowngradeCancellationEndpoint(subscriptionId),
    {}
  );
  return response.data;
};

export const createCompanySubscription = async (planId) => {
  const response = await api.post(COMPANY_SUBSCRIPTIONS_ENDPOINT, {
    plan_id: planId,
  });
  return response.data;
};

export const createCompanySubscriptionOrder = async (
  planId,
  isUpgrade = false,
  upgradeQuoteToken = null
) => {
  const response = await api.post(COMPANY_SUBSCRIPTION_ORDER_ENDPOINT, {
    plan_id: planId,
    is_upgrade: isUpgrade,
    ...(isUpgrade && upgradeQuoteToken
      ? { upgrade_quote_token: upgradeQuoteToken }
      : {}),
  });
  return response.data;
};

export const getCompanySubscriptionUpgradeQuote = async (planId) => {
  const response = await api.post(
    COMPANY_SUBSCRIPTION_UPGRADE_QUOTES_ENDPOINT,
    { plan_id: planId }
  );
  return response.data;
};

export const createCompanySubscriptionRenewalOrder = async () => {
  const response = await api.post(
    COMPANY_SUBSCRIPTION_RENEWAL_ORDER_ENDPOINT,
    {}
  );
  return response.data;
};

export const getPendingCompanySubscriptionPayment = async () => {
  const response = await api.get(COMPANY_SUBSCRIPTION_ORDER_ENDPOINT);
  return response.data;
};

export const getCompanySubscriptionPaymentHistory = async ({
  page = 1,
  page_size = 10,
  search = "",
  status = "",
  transactionType = "",
  startDate = "",
  endDate = "",
  signal,
} = {}) => {
  const response = await api.get(
    COMPANY_SUBSCRIPTION_PAYMENT_HISTORY_ENDPOINT,
    {
      params: {
        page,
        page_size,
        ...(search ? { search } : {}),
        ...(status ? { status } : {}),
        ...(transactionType
          ? { transaction_type: transactionType }
          : {}),
        ...(startDate ? { start_date: startDate } : {}),
        ...(endDate ? { end_date: endDate } : {}),
      },
      signal,
    }
  );
  return response.data;
};

export const getCompanyAICreditPurchaseOptions = async ({ signal } = {}) => {
  const response = await api.get(COMPANY_AI_CREDIT_PACKS_ENDPOINT, {
    signal,
  });
  return response.data;
};

export const createCompanyAICreditPackOrder = async (packId) => {
  const response = await api.post(
    `${COMPANY_AI_CREDIT_PACKS_ENDPOINT}${packId}/orders/`,
    {}
  );
  return response.data;
};

export const downloadCompanySubscriptionInvoice = async (paymentId) =>
  requestCompanySubscriptionInvoice(api, paymentId);

export const reconcileCompanySubscriptionPayment = async (identity = {}) => {
  const response = await api.post(
    COMPANY_SUBSCRIPTION_PAYMENT_RECONCILE_ENDPOINT,
    identity
  );
  return response.data;
};

export const verifyCompanySubscriptionPayment = async ({
  razorpay_order_id,
  razorpay_payment_id,
  razorpay_signature,
}) => {
  const response = await api.post(
    COMPANY_SUBSCRIPTION_PAYMENT_VERIFY_ENDPOINT,
    {
      razorpay_order_id,
      razorpay_payment_id,
      razorpay_signature,
    }
  );
  return response.data;
};

export const loadRazorpayCheckout = () => {
  if (typeof window === "undefined") {
    return Promise.reject(
      new Error("Razorpay Checkout is unavailable in this environment.")
    );
  }

  if (typeof window.Razorpay === "function") {
    return Promise.resolve(window.Razorpay);
  }

  if (razorpayCheckoutScriptPromise) {
    return razorpayCheckoutScriptPromise;
  }

  let scriptElement = null;
  razorpayCheckoutScriptPromise = new Promise((resolve, reject) => {
    let script = document.querySelector(
      'script[data-hireflow-razorpay-checkout="true"]'
    );

    if (script?.dataset.loaded === "true") {
      script.remove();
      script = null;
    }

    if (!script) {
      script = document.createElement("script");
      script.src = RAZORPAY_CHECKOUT_SCRIPT_URL;
      script.async = true;
      script.dataset.hireflowRazorpayCheckout = "true";
    }
    scriptElement = script;

    let timeoutId;
    const cleanup = () => {
      window.clearTimeout(timeoutId);
      script.removeEventListener("load", handleLoad);
      script.removeEventListener("error", handleError);
    };
    const handleLoad = () => {
      cleanup();
      script.dataset.loaded = "true";
      if (typeof window.Razorpay === "function") {
        resolve(window.Razorpay);
        return;
      }
      script.remove();
      reject(new Error("Razorpay Checkout did not initialize."));
    };
    const handleError = () => {
      cleanup();
      script.remove();
      reject(new Error("Razorpay Checkout could not be loaded."));
    };

    script.addEventListener("load", handleLoad, { once: true });
    script.addEventListener("error", handleError, { once: true });
    timeoutId = window.setTimeout(() => {
      cleanup();
      script.remove();
      reject(new Error("Razorpay Checkout timed out while loading."));
    }, RAZORPAY_CHECKOUT_LOAD_TIMEOUT_MS);

    if (!script.isConnected) {
      document.head.appendChild(script);
    }
  }).catch((error) => {
    if (
      scriptElement?.dataset.loaded === "true" &&
      typeof window.Razorpay !== "function"
    ) {
      scriptElement.remove();
    }
    razorpayCheckoutScriptPromise = null;
    throw error;
  });

  return razorpayCheckoutScriptPromise;
};
