import {
  useCallback,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";

import { NotificationSocketContext } from "./NotificationSocketContext";

import {
  getAdminUnreadNotificationCount,
} from "../../services/admin/adminService";
import {
  getCandidateUnreadNotificationCount,
} from "../../services/candidate/candidateNotificationService";
import {
  getCompanyUnreadNotificationCount,
} from "../../services/company/companyNotificationService";
import { issueNotificationWebSocketTicket } from "../../services/authService";
import {
  createInitialUnreadNotificationCountState,
  unreadNotificationCountReducer,
} from "./unreadNotificationCount";

const MAX_BUFFERED_EVENTS = 100;
const RECONNECT_MAX_DELAY_MS = 30000;
const VALID_ROLES = new Set(["CANDIDATE", "COMPANY", "ADMIN"]);

function readAuthSession() {
  const storages = [localStorage, sessionStorage];

  for (const storage of storages) {
    const accessToken = storage.getItem("accessToken");
    const rawUser = storage.getItem("user");
    if (!accessToken || !rawUser) {
      continue;
    }

    try {
      const user = JSON.parse(rawUser);
      if (VALID_ROLES.has(user?.role)) {
        return {
          accessToken,
          role: user.role,
          userId: String(user.id ?? user.pk ?? user.email ?? ""),
        };
      }
    } catch {
      return null;
    }
  }

  return null;
}

function unreadCountRequest(role) {
  if (role === "CANDIDATE") {
    return getCandidateUnreadNotificationCount();
  }
  if (role === "COMPANY") {
    return getCompanyUnreadNotificationCount();
  }
  if (role === "ADMIN") {
    return getAdminUnreadNotificationCount();
  }
  return Promise.reject(new Error("Unsupported notification role."));
}

function getWebSocketUrl(ticket) {
  const apiUrl = new URL(
    import.meta.env.VITE_API_BASE_URL,
    window.location.href,
  );
  const socketUrl = new URL("/ws/notifications/", apiUrl.origin);
  socketUrl.protocol = apiUrl.protocol === "https:" ? "wss:" : "ws:";
  socketUrl.searchParams.set("ticket", ticket);
  return socketUrl.toString();
}

export function NotificationSocketProvider({ children }) {
  const [unreadCountState, dispatchUnreadCount] = useReducer(
    unreadNotificationCountReducer,
    undefined,
    createInitialUnreadNotificationCountState,
  );
  const unreadCountStateRef = useRef(unreadCountState);
  const applyUnreadCountAction = useCallback((action) => {
    unreadCountStateRef.current = unreadNotificationCountReducer(
      unreadCountStateRef.current,
      action,
    );
    dispatchUnreadCount(action);
  }, []);
  const unreadCount = unreadCountState.count;
  const [notificationEvents, setNotificationEvents] = useState([]);
  const [notificationSequence, setNotificationSequence] = useState(0);
  const [reconciliationRevision, setReconciliationRevision] = useState(0);
  const [connectionStatus, setConnectionStatus] = useState("disconnected");
  const countRequestId = useRef(0);
  const sequenceRef = useRef(0);

  const changeUnreadCount = useCallback((change) => {
    applyUnreadCountAction({ type: "adjust", change });
  }, [applyUnreadCountAction]);

  useEffect(() => {
    let stopped = false;
    let generation = 0;
    let retryAttempt = 0;
    let socket = null;
    let reconnectTimer = null;
    let countRefreshTimer = null;
    let heartbeatTimer = null;
    let heartbeatTimeout = null;
    let activeIdentity = null;

    const refreshUnreadCount = async (role) => {
      const requestId = ++countRequestId.current;
      const revision = unreadCountStateRef.current.revision;
      try {
        const data = await unreadCountRequest(role);
        if (!stopped && requestId === countRequestId.current) {
          applyUnreadCountAction({
            type: "reconcile",
            count: data?.unread_count,
            revision,
          });
        }
      } catch (error) {
        if (!stopped) {
          console.error("Failed to reconcile notification count:", error);
        }
      }
    };

    const scheduleCountRefresh = (role) => {
      window.clearTimeout(countRefreshTimer);
      countRefreshTimer = window.setTimeout(
        () => refreshUnreadCount(role),
        50,
      );
    };

    const scheduleReconnect = (connectionGeneration) => {
      if (
        stopped ||
        connectionGeneration !== generation ||
        reconnectTimer
      ) {
        return;
      }

      const delay = Math.min(
        1000 * 2 ** retryAttempt,
        RECONNECT_MAX_DELAY_MS,
      );
      retryAttempt += 1;
      setConnectionStatus("reconnecting");
      reconnectTimer = window.setTimeout(() => {
        reconnectTimer = null;
        connect();
      }, delay);
    };

    const connect = async () => {
      const connectionGeneration = generation;
      const session = readAuthSession();
      if (!session) {
        activeIdentity = null;
        setConnectionStatus("disconnected");
        applyUnreadCountAction({ type: "reset" });
        setNotificationEvents([]);
        setNotificationSequence(0);
        sequenceRef.current = 0;
        return;
      }

      activeIdentity = `${session.role}:${session.userId}`;
      setConnectionStatus("connecting");
      refreshUnreadCount(session.role);

      try {
        const { ticket } = await issueNotificationWebSocketTicket();
        if (stopped || connectionGeneration !== generation) {
          return;
        }

        const nextSocket = new WebSocket(getWebSocketUrl(ticket));
        socket = nextSocket;

        nextSocket.onopen = () => {
          if (stopped || connectionGeneration !== generation) {
            nextSocket.close();
            return;
          }

          retryAttempt = 0;
          setConnectionStatus("connected");
          setReconciliationRevision((revision) => revision + 1);
          refreshUnreadCount(session.role);

          let lastPongAt = Date.now();
          const sendHeartbeat = () => {
            if (nextSocket.readyState !== WebSocket.OPEN) {
              return;
            }
            nextSocket.send(JSON.stringify({ type: "ping" }));
            heartbeatTimeout = window.setTimeout(() => {
              if (Date.now() - lastPongAt >= 15000) {
                nextSocket.close();
              }
            }, 15000);
            heartbeatTimer = window.setTimeout(sendHeartbeat, 25000);
          };
          heartbeatTimer = window.setTimeout(sendHeartbeat, 25000);

          nextSocket.addEventListener("message", (heartbeatMessage) => {
            try {
              if (JSON.parse(heartbeatMessage.data)?.type === "pong") {
                lastPongAt = Date.now();
                window.clearTimeout(heartbeatTimeout);
              }
            } catch {
              return;
            }
          });
        };

        nextSocket.onmessage = (message) => {
          if (stopped || connectionGeneration !== generation) {
            return;
          }

          let event;
          try {
            event = JSON.parse(message.data);
          } catch {
            return;
          }

          if (event?.type === "pong") {
            return;
          }

          const notification = event?.notification;
          if (
            event?.type !== "notification.created" ||
            notification?.id == null
          ) {
            return;
          }

          const notificationId = String(notification.id);
          if (
            unreadCountStateRef.current.seenNotificationIds.has(
              notificationId,
            )
          ) {
            return;
          }
          applyUnreadCountAction({
            type: "notification-created",
            notification,
          });
          const sequence = sequenceRef.current + 1;
          sequenceRef.current = sequence;
          setNotificationSequence(sequence);
          setNotificationEvents((previous) =>
            [
              ...previous,
              { sequence, notification },
            ].slice(-MAX_BUFFERED_EVENTS),
          );
          scheduleCountRefresh(session.role);
        };

        nextSocket.onerror = () => {
          nextSocket.close();
        };

        nextSocket.onclose = () => {
          window.clearTimeout(heartbeatTimer);
          window.clearTimeout(heartbeatTimeout);
          if (socket === nextSocket) {
            socket = null;
          }
          if (stopped || connectionGeneration !== generation) {
            return;
          }
          setConnectionStatus("disconnected");
          scheduleReconnect(connectionGeneration);
        };
      } catch (error) {
        if (stopped || connectionGeneration !== generation) {
          return;
        }
        console.error("Notification WebSocket connection failed:", error);
        setConnectionStatus("disconnected");
        scheduleReconnect(connectionGeneration);
      }
    };

    const restartConnection = () => {
      generation += 1;
      window.clearTimeout(reconnectTimer);
      window.clearTimeout(countRefreshTimer);
      window.clearTimeout(heartbeatTimer);
      window.clearTimeout(heartbeatTimeout);
      reconnectTimer = null;
      countRefreshTimer = null;
      countRequestId.current += 1;
      if (socket) {
        socket.onclose = null;
        socket.close(1000, "Authentication changed");
        socket = null;
      }

      const session = readAuthSession();
      const nextIdentity = session
        ? `${session.role}:${session.userId}`
        : null;
      if (activeIdentity !== nextIdentity || !session) {
        applyUnreadCountAction({ type: "reset" });
        setNotificationEvents([]);
        setNotificationSequence(0);
        sequenceRef.current = 0;
      }
      retryAttempt = 0;
      connect();
    };

    window.addEventListener("hireflow:auth-changed", restartConnection);
    window.addEventListener("storage", restartConnection);
    connect();

    return () => {
      stopped = true;
      generation += 1;
      window.clearTimeout(reconnectTimer);
      window.clearTimeout(countRefreshTimer);
      window.clearTimeout(heartbeatTimer);
      window.clearTimeout(heartbeatTimeout);
      window.removeEventListener(
        "hireflow:auth-changed",
        restartConnection,
      );
      window.removeEventListener("storage", restartConnection);
      if (socket) {
        socket.onclose = null;
        socket.close(1000, "Notification provider unmounted");
      }
    };
  }, [applyUnreadCountAction]);

  const value = useMemo(
    () => ({
      unreadCount,
      changeUnreadCount,
      notificationEvents,
      notificationSequence,
      reconciliationRevision,
      connectionStatus,
    }),
    [
      unreadCount,
      changeUnreadCount,
      notificationEvents,
      notificationSequence,
      reconciliationRevision,
      connectionStatus,
    ],
  );

  return (
    <NotificationSocketContext.Provider value={value}>
      {children}
    </NotificationSocketContext.Provider>
  );
}
