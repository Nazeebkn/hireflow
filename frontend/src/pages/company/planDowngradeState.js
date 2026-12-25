const PLAN_TIER_RANK = {
  STARTER: 1,
  GROWTH: 2,
  BUSINESS: 3,
};

const DOWNGRADE_STATUSES = new Set([
  "PAYMENT_PENDING",
  "CAPTURED",
  "PAYMENT_FAILED",
  "MANUAL_REVIEW",
  "PENDING",
  "APPLIED",
  "CANCELLED",
  "INVALIDATED",
]);

function isValidPlanSnapshot(plan) {
  return (
    plan &&
    Number.isSafeInteger(plan.id) &&
    typeof plan.name === "string" &&
    Object.prototype.hasOwnProperty.call(PLAN_TIER_RANK, plan.name) &&
    plan.price !== null &&
    plan.price !== undefined &&
    String(plan.price).trim() !== "" &&
    Number.isFinite(Number(plan.price)) &&
    Number(plan.price) >= 0 &&
    typeof plan.currency === "string" &&
    plan.currency.trim().length > 0 &&
    typeof plan.billing_interval === "string" &&
    plan.billing_interval.length > 0
  );
}

function isValidDate(value) {
  return typeof value === "string" && Number.isFinite(Date.parse(value));
}

export function getPlanChangeType(candidateName, currentName) {
  const candidateRank = PLAN_TIER_RANK[candidateName];
  const currentRank = PLAN_TIER_RANK[currentName];
  if (
    !Number.isInteger(candidateRank) ||
    !Number.isInteger(currentRank) ||
    candidateRank === currentRank
  ) {
    return null;
  }
  return candidateRank > currentRank ? "upgrade" : "downgrade";
}

export function isHigherPlanTier(candidateName, currentName) {
  return getPlanChangeType(candidateName, currentName) === "upgrade";
}

export function isLowerPlanTier(candidateName, currentName) {
  return getPlanChangeType(candidateName, currentName) === "downgrade";
}

export function isValidDowngradeRecord(downgrade, subscriptionId) {
  return (
    downgrade &&
    Number.isSafeInteger(downgrade.id) &&
    downgrade.subscription_id === subscriptionId &&
    DOWNGRADE_STATUSES.has(downgrade.status) &&
    (downgrade.payment_id === null ||
      Number.isSafeInteger(downgrade.payment_id)) &&
    (downgrade.payment_status === null ||
      ["PENDING", "SUCCESS", "FAILED", "REFUNDED"].includes(
        downgrade.payment_status
      )) &&
    isValidPlanSnapshot(downgrade.source_plan) &&
    isValidPlanSnapshot(downgrade.target_plan) &&
    isValidDate(downgrade.effective_at) &&
    isValidDate(downgrade.requested_at)
  );
}

function isValidDowngradeStatusRecord(downgrade, subscriptionId) {
  return (
    downgrade &&
    Number.isSafeInteger(downgrade.id) &&
    downgrade.subscription_id === subscriptionId &&
    DOWNGRADE_STATUSES.has(downgrade.status) &&
    downgrade.target_plan &&
    Object.prototype.hasOwnProperty.call(
      PLAN_TIER_RANK,
      downgrade.target_plan.name
    )
  );
}

export function isValidDowngradeStatusResponse(response, subscriptionId) {
  return (
    response &&
    response.subscription?.id === subscriptionId &&
    typeof response.subscription.status === "string" &&
    typeof response.subscription.plan_name === "string" &&
    (response.downgrade === null ||
      isValidDowngradeStatusRecord(response.downgrade, subscriptionId))
  );
}

export function isValidDowngradeMutationResponse(
  response,
  subscriptionId
) {
  return (
    response &&
    typeof response.idempotent === "boolean" &&
    isValidDowngradeRecord(response.downgrade, subscriptionId)
  );
}

export function isCancellableDowngrade(
  downgrade,
  subscriptionId,
  currentTime = Date.now()
) {
  return (
    isValidDowngradeRecord(downgrade, subscriptionId) &&
    downgrade.status === "PAYMENT_PENDING" &&
    downgrade.payment_status === "PENDING" &&
    Date.parse(downgrade.effective_at) > currentTime
  );
}

export function formatDowngradeDate(value) {
  if (!isValidDate(value)) {
    return "Not available";
  }

  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "long",
    timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
  }).format(new Date(value));
}
