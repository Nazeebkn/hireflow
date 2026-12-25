import assert from "node:assert/strict";
import test from "node:test";

import {
  createInitialUnreadNotificationCountState,
  unreadNotificationCountReducer,
} from "./unreadNotificationCount.js";

test("initial unread count is reconciled from the API response", () => {
  const state = unreadNotificationCountReducer(
    createInitialUnreadNotificationCountState(),
    { type: "reconcile", count: 3, revision: 0 },
  );

  assert.equal(state.count, 3);
});

test("unread socket events increment immediately and only once", () => {
  const notification = { id: 12, is_read: false };
  const state = unreadNotificationCountReducer(
    createInitialUnreadNotificationCountState(),
    { type: "notification-created", notification },
  );
  const duplicate = unreadNotificationCountReducer(state, {
    type: "notification-created",
    notification,
  });
  const alreadyRead = unreadNotificationCountReducer(state, {
    type: "notification-created",
    notification: { id: 13, is_read: true },
  });

  assert.equal(state.count, 1);
  assert.equal(duplicate.count, 1);
  assert.equal(alreadyRead.count, 1);
});

test("marking notifications read decrements the count and clamps at zero", () => {
  const initial = {
    ...createInitialUnreadNotificationCountState(),
    count: 2,
  };
  const afterOneRead = unreadNotificationCountReducer(initial, {
    type: "adjust",
    change: -1,
  });
  const afterAllRead = unreadNotificationCountReducer(afterOneRead, {
    type: "adjust",
    change: -1,
  });

  assert.equal(afterOneRead.count, 1);
  assert.equal(afterAllRead.count, 0);
});

test("reconnect reconciliation replaces the count without stale responses winning", () => {
  const afterSocketEvent = unreadNotificationCountReducer(
    createInitialUnreadNotificationCountState(),
    {
      type: "notification-created",
      notification: { id: 24, is_read: false },
    },
  );
  const staleResponse = unreadNotificationCountReducer(afterSocketEvent, {
    type: "reconcile",
    count: 0,
    revision: 0,
  });
  const reconnectResponse = unreadNotificationCountReducer(afterSocketEvent, {
    type: "reconcile",
    count: 4,
    revision: afterSocketEvent.revision,
  });

  assert.equal(staleResponse.count, 1);
  assert.equal(reconnectResponse.count, 4);
});
