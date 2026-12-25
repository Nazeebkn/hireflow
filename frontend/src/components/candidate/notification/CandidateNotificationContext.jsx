import { useMemo } from "react";
import { Outlet } from "react-router-dom";

import { CandidateNotificationContext } from "./candidateNotificationState";
import { CandidateProfileProvider } from "../profile/CandidateProfileContext";
import { useNotificationSocket } from "../../notifications/NotificationSocketContext";

export function CandidateNotificationProvider() {
  const { unreadCount, changeUnreadCount } = useNotificationSocket();

  const value = useMemo(
    () => ({ unreadCount, changeUnreadCount }),
    [unreadCount, changeUnreadCount],
  );

  return (
    <CandidateNotificationContext.Provider value={value}>
      <CandidateProfileProvider>
        <Outlet />
      </CandidateProfileProvider>
    </CandidateNotificationContext.Provider>
  );
}
