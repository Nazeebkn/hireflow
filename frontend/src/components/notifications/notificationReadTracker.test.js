import assert from "node:assert/strict";
import test from "node:test";

import { createNotificationReadTracker } from "./notificationReadTracker.js";

test("a notification can only start and complete one read transition", () => {
  const tracker = createNotificationReadTracker();

  assert.equal(tracker.begin(12), true);
  assert.equal(tracker.begin("12"), false);
  assert.equal(tracker.complete(12), true);
  assert.equal(tracker.complete("12"), false);
  assert.equal(tracker.begin(12), false);
});

test("failed requests can be retried", () => {
  const tracker = createNotificationReadTracker();

  assert.equal(tracker.begin(21), true);
  tracker.fail(21);
  assert.equal(tracker.begin(21), true);
});

test("mark all completes pending read transitions only once", () => {
  const tracker = createNotificationReadTracker();

  tracker.begin(31);
  assert.equal(tracker.markMany([31, 32]), 2);
  assert.equal(tracker.complete(31), false);
  assert.equal(tracker.markMany([31, 32]), 0);
});
