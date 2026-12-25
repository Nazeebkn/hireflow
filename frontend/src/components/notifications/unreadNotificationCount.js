export function createInitialUnreadNotificationCountState() {
  return {
    count: 0,
    revision: 0,
    seenNotificationIds: new Set(),
  };
}

export function unreadNotificationCountReducer(state, action) {
  switch (action.type) {
    case "reconcile":
      if (action.revision !== state.revision) {
        return state;
      }

      return {
        ...state,
        count: Math.max(0, Number(action.count) || 0),
      };

    case "notification-created": {
      const notification = action.notification;
      if (
        notification?.id == null ||
        state.seenNotificationIds.has(String(notification.id))
      ) {
        return state;
      }

      const seenNotificationIds = new Set(
        state.seenNotificationIds,
      );
      seenNotificationIds.add(String(notification.id));

      if (notification.is_read !== false) {
        return { ...state, seenNotificationIds };
      }

      return {
        count: state.count + 1,
        revision: state.revision + 1,
        seenNotificationIds,
      };
    }

    case "adjust":
      return {
        ...state,
        count: Math.max(0, state.count + action.change),
        revision: state.revision + 1,
      };

    case "reset":
      return {
        ...createInitialUnreadNotificationCountState(),
        revision: state.revision + 1,
      };

    default:
      return state;
  }
}
