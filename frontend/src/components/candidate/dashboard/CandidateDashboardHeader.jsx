import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import {
  AlertCircle,
  ChevronDown,
  Loader2,
  LogOut,
  X,
  UserRound,
} from "lucide-react";

import CandidateNotificationButton from "../notification/CandidateNotificationButton";
import { logout } from "../../../services/api";
import { useCandidateProfile } from "../profile/candidateProfileState";

function CandidateDashboardHeader({
  profile: pageProfile,
  subtitle,
  leadingAction,
  rightAccessory,
}) {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const {
    profile: sharedProfile,
    profileLoading,
  } = useCandidateProfile();
  const profile = pageProfile || sharedProfile;
  const profileMenuRef = useRef(null);
  const [profileMenuPath, setProfileMenuPath] = useState(null);
  const [showLogoutConfirmation, setShowLogoutConfirmation] =
    useState(false);
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const showProfileMenu = profileMenuPath === pathname;

  const normalizedPath = pathname.replace(/\/+$/, "");
  const pageTitle =
    normalizedPath === "/candidate/dashboard"
      ? "Dashboard"
      : normalizedPath === "/candidate/jobs"
        ? "Search Jobs"
        : /^\/candidate\/jobs\/[^/]+$/.test(normalizedPath)
          ? "Job Details"
          : normalizedPath === "/candidate/applications"
            ? "My Applications"
            : /^\/candidate\/applications\/[^/]+$/.test(normalizedPath)
              ? "Application Details"
              : normalizedPath === "/candidate/profile"
                ? "Profile"
                : normalizedPath === "/candidate/settings"
                  ? "Settings"
                  : normalizedPath === "/candidate/profile-completion"
                    ? "Profile Completion"
                    : /^\/candidate\/interviews\/[^/]+\/session$/.test(
                          normalizedPath,
                        )
                      ? "AI Interview Session"
                      : /^\/candidate\/interviews\/[^/]+$/.test(
                            normalizedPath,
                          )
                        ? "AI Interview"
                        : /^\/candidate\/hr-interviews\/[^/]+\/room$/.test(
                              normalizedPath,
                            )
                          ? "HR Interview"
                          : "Candidate Portal";

  const fullName = [
    profile?.first_name,
    profile?.last_name,
  ]
    .filter(Boolean)
    .join(" ");
  const initial = fullName.charAt(0).toUpperCase();

  useEffect(() => {
    if (!showProfileMenu) {
      return undefined;
    }

    const handlePointerDown = (event) => {
      if (!profileMenuRef.current?.contains(event.target)) {
        setProfileMenuPath(null);
      }
    };

    const handleKeyDown = (event) => {
      if (event.key === "Escape") {
        setProfileMenuPath(null);
      }
    };

    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);

    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [showProfileMenu]);

  const handleLogout = () => {
    setProfileMenuPath(null);
    setShowLogoutConfirmation(true);
  };

  const confirmLogout = () => {
    setIsLoggingOut(true);
    setTimeout(logout, 2000);
  };

  return (
    <>
      <header className="flex h-[76px] shrink-0 items-center justify-between border-b border-border bg-surface px-6 lg:px-8">

        {/* Page Context */}
        <div className="flex min-w-0 items-center gap-3">
          {leadingAction}
          <div className="min-w-0">
            <h2 className="text-lg font-semibold text-text">
              {pageTitle}
            </h2>

            <p className="mt-0.5 text-sm text-text-secondary">
              {subtitle ||
                (pageTitle === "Dashboard"
                  ? "Manage your career and job search activities"
                  : "Manage your candidate portal")}
            </p>
          </div>
        </div>

        {/* Right Side */}
        <div className="flex shrink-0 items-center gap-3">

          {/* Notification */}
          <CandidateNotificationButton />

          {/* Profile */}
          <div className="relative" ref={profileMenuRef}>
            <button
              type="button"
              onClick={() =>
                setProfileMenuPath((previous) =>
                  previous === pathname ? null : pathname
                )
              }
              aria-haspopup="menu"
              aria-expanded={showProfileMenu}
              className="flex items-center gap-3 rounded-xl border border-border bg-surface px-3 py-2 transition hover:bg-background"
            >

              {/* Avatar */}
              <div className="flex h-10 w-10 items-center justify-center overflow-hidden rounded-full bg-primary text-sm font-semibold text-white">

                {profile?.profile_picture ? (
                  <img
                    src={profile.profile_picture}
                    alt={fullName || "Candidate profile"}
                    className="h-full w-full object-cover"
                  />
                ) : initial ? (
                  initial
                ) : (
                  <UserRound size={20} />
                )}

              </div>

              {/* Name */}
              <div className="hidden text-left sm:block">

                <p className="text-sm font-semibold text-text">
                  {fullName ||
                    (profileLoading
                      ? "Loading profile..."
                      : "Profile unavailable")}
                </p>

                <p className="text-xs text-text-secondary">
                  Candidate Account
                </p>

              </div>

              <ChevronDown
                size={17}
                className="hidden text-text-secondary sm:block"
              />

            </button>

            {showProfileMenu && (
              <div
                role="menu"
                className="absolute right-0 top-full z-40 mt-2 w-56 overflow-hidden rounded-xl border border-border bg-surface py-1 shadow-xl"
              >
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setProfileMenuPath(null);
                    navigate("/candidate/profile");
                  }}
                  className="flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm text-text transition hover:bg-background"
                >
                  <UserRound size={16} />
                  Profile
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={handleLogout}
                  className="flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm text-text transition hover:bg-background"
                >
                  <LogOut size={16} />
                  Logout
                </button>
              </div>
            )}
          </div>

          {rightAccessory}
        </div>
      </header>

      {showLogoutConfirmation && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl border border-border bg-surface p-6 shadow-2xl">
            <div className="flex items-start justify-between">
              <div className="flex items-center gap-3">
                <div className="flex h-11 w-11 items-center justify-center rounded-full bg-primary/10 text-primary">
                  <AlertCircle size={22} />
                </div>
                <div>
                  <h2 className="text-lg font-semibold text-text">
                    Logout
                  </h2>
                  <p className="mt-0.5 text-sm text-text-secondary">
                    Confirm your logout
                  </p>
                </div>
              </div>

              {!isLoggingOut && (
                <button
                  type="button"
                  onClick={() => setShowLogoutConfirmation(false)}
                  className="rounded-lg p-1.5 text-text-secondary transition hover:bg-background hover:text-text"
                  aria-label="Close logout confirmation"
                >
                  <X size={20} />
                </button>
              )}
            </div>

            {!isLoggingOut ? (
              <>
                <p className="mt-5 text-sm leading-6 text-text-secondary">
                  Are you sure you want to logout from your HireFlow
                  candidate account?
                </p>
                <div className="mt-6 flex justify-end gap-3">
                  <button
                    type="button"
                    onClick={() => setShowLogoutConfirmation(false)}
                    className="rounded-xl border border-border px-5 py-2.5 text-sm font-medium text-text transition hover:bg-background"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={confirmLogout}
                    className="rounded-xl bg-primary px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-primary/90"
                  >
                    Logout
                  </button>
                </div>
              </>
            ) : (
              <div className="flex flex-col items-center justify-center py-8">
                <div className="flex h-14 w-14 items-center justify-center rounded-full bg-primary/10 text-primary">
                  <Loader2 size={28} className="animate-spin" />
                </div>
                <h3 className="mt-4 text-base font-semibold text-text">
                  Logging out...
                </h3>
                <p className="mt-1 text-sm text-text-secondary">
                  Please wait a moment.
                </p>
              </div>
            )}
          </div>
        </div>
      )}
    </>
  );
}

export default CandidateDashboardHeader;