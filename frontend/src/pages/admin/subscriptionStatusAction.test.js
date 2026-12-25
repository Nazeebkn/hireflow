import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  canScheduleSubscriptionCancellation,
  getCancellationActionErrorMessage,
  isCancellationScheduledResponse,
} from "./subscriptionStatusAction.js";

describe("admin subscription status actions", () => {
  it("allows scheduling only for active subscriptions without a scheduled cancellation", () => {
    assert.equal(
      canScheduleSubscriptionCancellation({
        status: "ACTIVE",
        cancel_at_period_end: false,
      }),
      true,
    );
    assert.equal(
      canScheduleSubscriptionCancellation({
        status: "ACTIVE",
        cancel_at_period_end: true,
      }),
      false,
    );
    assert.equal(
      canScheduleSubscriptionCancellation({
        status: "PENDING",
        cancel_at_period_end: false,
      }),
      false,
    );
  });

  it("accepts only a confirmed scheduled-cancellation response", () => {
    assert.equal(
      isCancellationScheduledResponse({
        status: "ACTIVE",
        cancellation_scheduled: true,
      }),
      true,
    );
    assert.equal(
      isCancellationScheduledResponse({
        status: "CANCELLED",
        cancellation_scheduled: true,
      }),
      false,
    );
    assert.equal(
      isCancellationScheduledResponse({
        status: "ACTIVE",
        cancellation_scheduled: false,
      }),
      false,
    );
  });

  it("surfaces API validation details and provides a useful fallback", () => {
    assert.equal(
      getCancellationActionErrorMessage({
        response: { data: { action: ["Invalid action."] } },
      }),
      "Invalid action.",
    );
    assert.equal(
      getCancellationActionErrorMessage(new Error("Network unavailable")),
      "Network unavailable",
    );
    assert.equal(
      getCancellationActionErrorMessage({}),
      "The subscription cancellation could not be scheduled.",
    );
  });

});
