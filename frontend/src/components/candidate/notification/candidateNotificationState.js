import { createContext, useContext } from "react";

export const CandidateNotificationContext = createContext(null);

export function useCandidateNotifications() {
  const context = useContext(CandidateNotificationContext);

  if (!context) {
    throw new Error(
      "Candidate notifications must be used within CandidateNotificationProvider.",
    );
  }

  return context;
}
