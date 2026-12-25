export function canScheduleSubscriptionCancellation(subscription) {
  return (
    subscription?.status === "ACTIVE" &&
    !subscription.cancel_at_period_end
  );
}

export function isCancellationScheduledResponse(response) {
  return (
    response?.cancellation_scheduled === true &&
    response.status === "ACTIVE"
  );
}

export function getCancellationActionErrorMessage(error) {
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

  const messages = collectMessages(error?.response?.data);
  return (
    messages.join(" ") ||
    error?.message ||
    "The subscription cancellation could not be scheduled."
  );
}
