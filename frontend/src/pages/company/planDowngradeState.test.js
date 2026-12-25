import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  formatDowngradeDate,
  getPlanChangeType,
  isCancellableDowngrade,
  isHigherPlanTier,
  isLowerPlanTier,
  isValidDowngradeMutationResponse,
  isValidDowngradeStatusResponse,
} from "./planDowngradeState.js";

function makeDowngrade(overrides = {}) {
  return {
    id: 8,
    subscription_id: 12,
    status: "PAYMENT_PENDING",
    payment_id: 5,
    payment_status: "PENDING",
    payment_verified_at: null,
    payment_amount: "100.00",
    payment_currency: "INR",
    source_plan: {
      id: 3,
      name: "BUSINESS",
      price: "500.00",
      currency: "INR",
      billing_interval: "MONTHLY",
    },
    target_plan: {
      id: 1,
      name: "STARTER",
      price: "100.00",
      currency: "INR",
      billing_interval: "YEARLY",
      active_job_limit: 1,
      monthly_publication_limit: 2,
      monthly_ai_credit_allowance: 10,
    },
    effective_at: "2030-02-01T10:00:00Z",
    requested_at: "2030-01-01T10:00:00Z",
    applied_at: null,
    cancelled_at: null,
    invalidated_at: null,
    resolution_reason: "",
    ...overrides,
  };
}

describe("scheduled plan downgrade state", () => {
  it("classifies only strict tier changes as upgrades or downgrades", () => {
    assert.equal(getPlanChangeType("GROWTH", "BUSINESS"), "downgrade");
    assert.equal(getPlanChangeType("STARTER", "BUSINESS"), "downgrade");
    assert.equal(getPlanChangeType("STARTER", "GROWTH"), "downgrade");
    assert.equal(isLowerPlanTier("BUSINESS", "BUSINESS"), false);
    assert.equal(isLowerPlanTier("BUSINESS", "GROWTH"), false);
    assert.equal(isHigherPlanTier("BUSINESS", "GROWTH"), true);
    assert.equal(getPlanChangeType("UNKNOWN", "GROWTH"), null);
  });

  it("accepts the backend GET response with current subscription and record", () => {
    const record = makeDowngrade();
    assert.equal(
      isValidDowngradeStatusResponse(
        {
          subscription: {
            id: 12,
            status: "ACTIVE",
            plan_name: "BUSINESS",
          },
          downgrade: record,
        },
        12
      ),
      true
    );
    assert.equal(
      isValidDowngradeStatusResponse(
        {
          subscription: {
            id: 12,
            status: "ACTIVE",
            plan_name: "BUSINESS",
          },
          downgrade: null,
        },
        12
      ),
      true
    );
  });

  it("accepts pending, cancelled, failed, and null GET downgrade states", () => {
    const subscription = {
      id: 12,
      status: "ACTIVE",
      plan_name: "BUSINESS",
    };
    const makeStatusResponse = (downgrade, currentSubscription = subscription) =>
      isValidDowngradeStatusResponse(
        { subscription: currentSubscription, downgrade },
        12
      );

    assert.equal(
      makeStatusResponse({
        id: 8,
        subscription_id: 12,
        status: "PAYMENT_PENDING",
        target_plan: { name: "STARTER" },
      }),
      true
    );
    assert.equal(
      makeStatusResponse({
        id: 8,
        subscription_id: 12,
        status: "PENDING",
        target_plan: { name: "STARTER" },
      }),
      true
    );
    assert.equal(
      makeStatusResponse({
        id: 8,
        subscription_id: 12,
        status: "CANCELLED",
        target_plan: { name: "STARTER" },
      }),
      true
    );
    assert.equal(
      makeStatusResponse({
        id: 8,
        subscription_id: 12,
        status: "PAYMENT_FAILED",
        payment_status: "FAILED",
        target_plan: { name: "STARTER" },
      }),
      true
    );
    assert.equal(makeStatusResponse(null), true);
    assert.equal(
      makeStatusResponse(null, {
        ...subscription,
        status: "PENDING",
      }),
      true
    );
  });

  it("rejects mismatched subscriptions and malformed downgrade records", () => {
    assert.equal(
      isValidDowngradeStatusResponse(
        {
          subscription: {
            id: 99,
            status: "ACTIVE",
            plan_name: "BUSINESS",
          },
          downgrade: makeDowngrade(),
        },
        12
      ),
      false
    );
    assert.equal(
      isValidDowngradeMutationResponse(
        {
          idempotent: false,
          downgrade: makeDowngrade({
            effective_at: "not-a-date",
          }),
        },
        12
      ),
      false
    );
    assert.equal(
      isValidDowngradeMutationResponse(
        {
          idempotent: false,
          downgrade: makeDowngrade({
            target_plan: {
              ...makeDowngrade().target_plan,
              price: "-1.00",
            },
          }),
        },
        12
      ),
      false
    );
  });

  it("validates the backend mutation wrapper and idempotency field", () => {
    assert.equal(
      isValidDowngradeMutationResponse(
        { idempotent: false, downgrade: makeDowngrade() },
        12
      ),
      true
    );
    assert.equal(
      isValidDowngradeMutationResponse(
        { downgrade: makeDowngrade() },
        12
      ),
      false
    );
  });

  it("allows cancellation only for a pending downgrade before its effective date", () => {
    const pending = makeDowngrade();
    const beforeEffectiveDate = Date.parse("2030-01-31T23:59:59Z");
    const atEffectiveDate = Date.parse(pending.effective_at);

    assert.equal(
      isCancellableDowngrade(pending, 12, beforeEffectiveDate),
      true
    );
    assert.equal(
      isCancellableDowngrade(pending, 12, atEffectiveDate),
      false
    );
    assert.equal(
      isCancellableDowngrade(
        { ...pending, status: "APPLIED" },
        12,
        beforeEffectiveDate
      ),
      false
    );
    assert.equal(
      isCancellableDowngrade(
        {
          ...pending,
          status: "PENDING",
          payment_status: "SUCCESS",
        },
        12,
        beforeEffectiveDate
      ),
      false
    );
  });

  it("formats the backend effective date and rejects invalid values", () => {
    assert.notEqual(
      formatDowngradeDate("2030-02-01T10:00:00Z"),
      "Not available"
    );
    assert.equal(formatDowngradeDate("not-a-date"), "Not available");
  });
});
