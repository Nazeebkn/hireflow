import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  formatReactivationTime,
  getSubscriptionActionSuccessContent,
  getSubscriptionReactivationState,
  isValidSubscriptionReactivationResponse,
  submitSubscriptionAction,
  submitSubscriptionReactivation,
  subscriptionSuccessDialogReducer,
} from "./subscriptionReactivationState.js";

const subscriptionId = 12;
const cancellationTime = Date.parse("2030-01-01T10:00:00Z");
const subscription = {
  id: subscriptionId,
  status: "ACTIVE",
  end_date: "2030-02-01T10:00:00Z",
};
const cancellationStatus = {
  status: "ACTIVE",
  cancellation_scheduled: true,
  cancellation_requested_at: new Date(cancellationTime).toISOString(),
};

function makeReactivationResponse(overrides = {}) {
  return {
    subscription_id: subscriptionId,
    status: "ACTIVE",
    cancellation_scheduled: false,
    cancellation_requested_at: null,
    effective_at: null,
    message:
      "Subscription reactivated. It remains active until its existing expiry date.",
    ...overrides,
  };
}

function createDeferred() {
  let resolve;
  const promise = new Promise((complete) => {
    resolve = complete;
  });
  return { promise, resolve };
}

describe("subscription reactivation state", () => {
  it("allows only scheduled active subscriptions before expiry and the cutoff", () => {
    const currentTime = cancellationTime + 23 * 60 * 60 * 1000;
    const state = getSubscriptionReactivationState(
      subscription,
      cancellationStatus,
      currentTime
    );

    assert.equal(state.eligible, true);
    assert.equal(state.remainingMs, 60 * 60 * 1000);
    assert.equal(formatReactivationTime(state.remainingMs), "1h 0m 0s");
  });

  it("rejects reactivation at and after the 24-hour cutoff", () => {
    const cutoff = cancellationTime + 24 * 60 * 60 * 1000;

    assert.equal(
      getSubscriptionReactivationState(
        subscription,
        cancellationStatus,
        cutoff
      ).reason,
      "window_expired"
    );
    assert.equal(
      getSubscriptionReactivationState(
        subscription,
        cancellationStatus,
        cutoff + 1
      ).reason,
      "window_expired"
    );
  });

  it("rejects expired subscriptions and missing cancellation timestamps", () => {
    assert.equal(
      getSubscriptionReactivationState(
        { ...subscription, end_date: new Date(cancellationTime).toISOString() },
        cancellationStatus,
        cancellationTime
      ).reason,
      "expired"
    );
    assert.equal(
      getSubscriptionReactivationState(subscription, {
        ...cancellationStatus,
        cancellation_requested_at: null,
      }).reason,
      "invalid_timestamp"
    );
  });

  it("accepts a verified API success and invokes the refresh callback", async () => {
    const response = makeReactivationResponse();
    assert.equal(
      isValidSubscriptionReactivationResponse(response, subscriptionId),
      true
    );

    const inFlightRef = { current: false };
    let refreshed = false;
    let reportedError = null;
    const completed = await submitSubscriptionReactivation({
      inFlightRef,
      subscriptionId,
      requestReactivation: async () => response,
      onSuccess: async () => {
        refreshed = true;
      },
      onError: (error) => {
        reportedError = error;
      },
    });

    assert.equal(completed, true);
    assert.equal(refreshed, true);
    assert.equal(reportedError, null);
    assert.equal(inFlightRef.current, false);
  });

  it("surfaces API failures without invoking the success callback", async () => {
    const inFlightRef = { current: false };
    const failure = new Error("Reactivation is no longer available.");
    let successCalled = false;
    let reportedError = null;

    const completed = await submitSubscriptionReactivation({
      inFlightRef,
      subscriptionId,
      requestReactivation: async () => {
        throw failure;
      },
      onSuccess: () => {
        successCalled = true;
      },
      onError: (error) => {
        reportedError = error;
      },
    });

    assert.equal(completed, false);
    assert.equal(successCalled, false);
    assert.equal(reportedError, failure);
    assert.equal(inFlightRef.current, false);
  });

  it("builds the cancellation success confirmation with the actual expiry date", () => {
    const success = getSubscriptionActionSuccessContent(
      "cancellation",
      "1 Feb 2030"
    );

    assert.equal(success.title, "Cancellation Scheduled");
    assert.equal(
      success.message,
      "Your subscription cancellation has been scheduled successfully."
    );
    assert.equal(success.expiryDate, "1 Feb 2030");
    assert.match(success.details.join(" "), /remains active/);
    assert.match(success.details.join(" "), /subscription benefits/);
    assert.match(success.details.join(" "), /within 24 hours/);
  });

  it("builds the reactivation success confirmation without a charge", () => {
    const success = getSubscriptionActionSuccessContent(
      "reactivation",
      "1 Feb 2030",
      "BUSINESS"
    );

    assert.equal(success.title, "Subscription Reactivated");
    assert.equal(
      success.message,
      "Your subscription is active and cancellation has been reversed."
    );
    assert.equal(success.expiryDate, "1 Feb 2030");
    assert.match(success.details.join(" "), /BUSINESS plan remains unchanged/);
    assert.match(success.details.join(" "), /expiry date remains unchanged/);
    assert.match(success.details.join(" "), /No additional payment was charged/);
  });

  it("does not show success when a cancellation API request fails", async () => {
    const inFlightRef = { current: false };
    const failure = new Error("Cancellation could not be scheduled.");
    let successDialog = null;
    let reportedError = null;

    const completed = await submitSubscriptionAction({
      inFlightRef,
      request: async () => {
        throw failure;
      },
      validateResponse: () => true,
      invalidResponseMessage: "Invalid cancellation response.",
      onSuccess: (response) => {
        successDialog = getSubscriptionActionSuccessContent(
          "cancellation",
          response.effective_at
        );
      },
      onError: (error) => {
        reportedError = error;
      },
    });

    assert.equal(completed, false);
    assert.equal(successDialog, null);
    assert.equal(reportedError, failure);
  });

  it("shows loading while pending and refreshes subscription data on success", async () => {
    const inFlightRef = { current: false };
    const deferred = createDeferred();
    let loading = false;
    let requestCount = 0;
    let refreshCount = 0;
    let successDialog = null;
    const request = () => {
      requestCount += 1;
      return deferred.promise;
    };
    const options = {
      inFlightRef,
      request,
      validateResponse: (response) => response?.status === "ACTIVE",
      invalidResponseMessage: "Invalid cancellation response.",
      onStart: () => {
        loading = true;
      },
      onSuccess: async (response) => {
        successDialog = getSubscriptionActionSuccessContent(
          "cancellation",
          response.effective_at
        );
        refreshCount += 1;
      },
      onError: () => {},
      onSettled: () => {
        loading = false;
      },
    };
    const firstRequest = submitSubscriptionAction(options);

    assert.equal(loading, true);
    assert.equal(successDialog, null);
    assert.equal(
      await submitSubscriptionAction(options),
      false
    );
    assert.equal(requestCount, 1);
    deferred.resolve({
      status: "ACTIVE",
      effective_at: "1 Feb 2030",
    });

    assert.equal(await firstRequest, true);
    assert.equal(loading, false);
    assert.equal(refreshCount, 1);
    assert.equal(successDialog.expiryDate, "1 Feb 2030");
  });

  it("keeps the success confirmation until the Done action dismisses it", () => {
    const success = getSubscriptionActionSuccessContent(
      "reactivation",
      "1 Feb 2030",
      "BUSINESS"
    );
    const visible = subscriptionSuccessDialogReducer(null, {
      type: "show",
      content: success,
    });
    const dismissed = subscriptionSuccessDialogReducer(visible, {
      type: "dismiss",
    });

    assert.equal(visible, success);
    assert.equal(dismissed, null);
    assert.equal(subscriptionSuccessDialogReducer(visible, { type: "noop" }), visible);
  });

  it("prevents duplicate submissions while the API request is pending", async () => {
    const inFlightRef = { current: false };
    const deferred = createDeferred();
    let requestCount = 0;
    let successCount = 0;
    const requestReactivation = () => {
      requestCount += 1;
      return deferred.promise;
    };
    const firstRequest = submitSubscriptionReactivation({
      inFlightRef,
      subscriptionId,
      requestReactivation,
      onSuccess: () => {
        successCount += 1;
      },
      onError: () => {},
    });
    const duplicateRequest = await submitSubscriptionReactivation({
      inFlightRef,
      subscriptionId,
      requestReactivation,
      onSuccess: () => {
        successCount += 1;
      },
      onError: () => {},
    });

    assert.equal(duplicateRequest, false);
    assert.equal(requestCount, 1);
    deferred.resolve(makeReactivationResponse());
    assert.equal(await firstRequest, true);
    assert.equal(successCount, 1);
    assert.equal(inFlightRef.current, false);
  });
});
