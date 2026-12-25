import { createContext, useContext } from "react";

export const NotificationSocketContext = createContext(null);

export function useNotificationSocket() {
  const context = useContext(NotificationSocketContext);
  if (!context) {
    throw new Error(
      "Notification socket hooks must be used within NotificationSocketProvider.",
    );
  }
  return context;
}
