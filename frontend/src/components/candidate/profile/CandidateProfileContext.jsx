import {
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";
import { Outlet, useLocation } from "react-router-dom";

import { getCandidateProfile } from "../../../services/candidate/candidateProfileService";
import { CandidateProfileContext } from "./candidateProfileState";

const profileManagedByPage = new Set([
  "/candidate/dashboard",
  "/candidate/profile",
  "/candidate/profile-completion",
]);

export function CandidateProfileProvider() {
  const { pathname } = useLocation();
  const [profile, setProfileState] = useState(null);
  const [profileResolved, setProfileResolved] = useState(false);

  const setCandidateProfile = useCallback((nextProfile) => {
    setProfileState(nextProfile);
    setProfileResolved(true);
  }, []);

  useEffect(() => {
    const normalizedPath = pathname.replace(/\/+$/, "");

    if (
      profileResolved ||
      profileManagedByPage.has(normalizedPath)
    ) {
      return undefined;
    }

    let active = true;

    getCandidateProfile()
      .then((data) => {
        if (active) {
          setCandidateProfile(data);
        }
      })
      .catch((error) => {
        if (!active) {
          return;
        }

        if (error.response?.status !== 404) {
          console.error("Failed to load candidate profile:", error);
        }

        setCandidateProfile(null);
      });

    return () => {
      active = false;
    };
  }, [pathname, profileResolved, setCandidateProfile]);

  const value = useMemo(
    () => ({
      profile,
      profileLoading: !profileResolved,
      setCandidateProfile,
    }),
    [profile, profileResolved, setCandidateProfile],
  );

  return (
    <CandidateProfileContext.Provider value={value}>
      <Outlet />
    </CandidateProfileContext.Provider>
  );
}
