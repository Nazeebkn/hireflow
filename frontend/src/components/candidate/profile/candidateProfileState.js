import { createContext, useContext } from "react";

export const CandidateProfileContext = createContext(null);

export function useCandidateProfile() {
  const context = useContext(CandidateProfileContext);

  if (!context) {
    throw new Error(
      "Candidate profile must be used within CandidateProfileProvider.",
    );
  }

  return context;
}
