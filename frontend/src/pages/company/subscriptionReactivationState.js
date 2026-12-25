const REACTIVATION_WINDOW_MS = 24 * 60 * 60 * 1000;

export function getSubscriptionReactivationState(
  subscription,
  cancellationStatus,
  currentTime = Date.now()
) {
  if (
    subscription?.status !== "ACTIVE" ||
    cancellationStatus?.status !== "ACTIVE" ||
    cancellationStatus.cancellation_scheduled !== true
  ) {
    return { eligible: false, reason: "not_scheduled", remainingMs: 0 };
  }

  const cancellationTime = Date.parse(
    cancellationStatus.cancellation_requested_at
  );
  if (!Number.isFinite(cancellationTime)) {
    return { eligible: false, reason: "invalid_timestamp", remainingMs: 0 };
  }

  const expiryTime = Date.parse(subscription.end_date);
  if (!Number.isFinite(expiryTime)) {
    return { eligible: false, reason: "expiry_unavailable", remainingMs: 0 };
  }
  if (expiryTime <= currentTime) {
    return { eligible: false, reason: "expired", remainingMs: 0 };
  }

  const remainingMs =
    cancellationTime + REACTIVATION_WINDOW_MS - currentTime;
  if (remainingMs <= 0) {
    return { eligible: false, reason: "window_expired", remainingMs: 0 };
  }

  return { eligible: true, reason: null, remainingMs };
}

export function formatReactivationTime(remainingMs) {
  const totalSeconds = Math.max(0, Math.ceil(remainingMs / 1000));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  return `${hours}h ${minutes}m ${seconds}s`;
}

export function isValidSubscriptionReactivationResponse(
  response,
  subscriptionId
) {
  return (
    response?.subscription_id === subscriptionId &&
    response.status === "ACTIVE" &&
    response.cancellation_scheduled === false &&
    response.cancellation_requested_at === null &&
    typeof response.message === "string" &&
    response.message.toLowerCase().includes("reactivated")
  );
}

export function getSubscriptionActionSuccessContent(
  action,
  expiryDate,
  planName
) {
  if (action === "cancellation") {
    return {
      title: "Cancellation Scheduled",
      message:
        "Your subscription cancellation has been scheduled successfully.",
      expiryDate,
      details: [
        "Your current subscription remains active until its existing expiry date.",
        "You can continue using subscription benefits until expiry.",
        "Reactivation is available only within 24 hours from the cancellation timestamp.",
      ],
    };
  }

  if (action === "reactivation") {
    return {
      title: "Subscription Reactivated",
      message:
        "Your subscription is active and cancellation has been reversed.",
      expiryDate,
      details: [
        `Your existing ${planName || "subscription"} plan remains unchanged.`,
        "The original expiry date remains unchanged.",
        "No additional payment was charged.",
      ],
    };
  }

  throw new Error("Unknown subscription action.");
}

export function subscriptionSuccessDialogReducer(state, action) {
  if (action.type === "show") {
    return action.content;
  }
  if (action.type === "dismiss") {
    return null;
  }
  return state;
}

export async function submitSubscriptionAction({
  inFlightRef,
  request,
  validateResponse,
  invalidResponseMessage,
  onStart,
  onSuccess,
  onError,
  onSettled,
}) {
  if (inFlightRef.current) {
    return false;
  }

  inFlightRef.current = true;
  try {
    onStart?.();
    const response = await request();
    if (!validateResponse(response)) {
      throw new Error(invalidResponseMessage);
    }

    await onSuccess(response);
    return true;
  } catch (error) {
    onError(error);
    return false;
  } finally {
    inFlightRef.current = false;
    onSettled?.();
  }
}

export function submitSubscriptionReactivation({
  subscriptionId,
  requestReactivation,
  ...options
}) {
  return submitSubscriptionAction({
    ...options,
    request: () => requestReactivation(subscriptionId),
    validateResponse: (response) =>
      isValidSubscriptionReactivationResponse(response, subscriptionId),
    invalidResponseMessage:
      "The reactivation response could not be verified. Refresh your subscription status.",
  });
}
