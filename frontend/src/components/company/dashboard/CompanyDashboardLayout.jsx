import { useState } from "react";
import { Building2 } from "lucide-react";
import { useNavigate } from "react-router-dom";

import DashboardSidebar from "./DashboardSidebar";

import CompanyNotificationPanel from "../notification/CompanyNotificationPanel";

import { useNotificationSocket } from "../../notifications/NotificationSocketContext";

function CompanyProfileAvatar({ companyProfile }) {
  const [failedLogo, setFailedLogo] = useState(null);
  const logoUrl =
    typeof companyProfile?.company_logo === "string"
      ? companyProfile.company_logo.trim()
      : "";
  const companyName =
    typeof companyProfile?.company_name === "string"
      ? companyProfile.company_name.trim()
      : "";
  const initials = companyName
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part.charAt(0).toUpperCase())
    .join("");

  return (
    <div className="flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-full border border-border bg-background">
      {logoUrl && failedLogo !== logoUrl ? (
        <img
          src={logoUrl}
          alt={companyName ? `${companyName} logo` : "Company logo"}
          className="h-full w-full object-cover"
          onError={() => setFailedLogo(logoUrl)}
        />
      ) : initials ? (
        <span
          aria-hidden="true"
          className="text-sm font-semibold text-primary"
        >
          {initials}
        </span>
      ) : (
        <Building2
          aria-hidden="true"
          size={18}
          className="text-text-secondary"
        />
      )}
    </div>
  );
}

function CompanyDashboardLayout({
  children,
  companyProfile,
  title = "Dashboard",
  subtitle = "Manage your recruitment activities",
}) {
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);
  const [isAccountMenuOpen, setIsAccountMenuOpen] = useState(false);

  const [isNotificationOpen, setIsNotificationOpen] =
    useState(false);

  const { unreadCount, changeUnreadCount } = useNotificationSocket();

  const navigate = useNavigate();

  const handleSettingsClick = () => {
    setIsAccountMenuOpen(false);
    navigate("/company/settings");
  };

  const handleLogoutClick = () => {
    setIsAccountMenuOpen(false);

    // Keep your existing logout logic/modal here
  };

  return (
    <div className="min-h-screen bg-background">
      {/* Desktop Sidebar */}
      <div className="hidden lg:block">
        <DashboardSidebar />
      </div>

      {/* Mobile Header */}
      <header className="sticky top-0 z-40 flex h-16 items-center justify-between border-b border-border bg-surface px-4 lg:hidden">
        <div>
          <h1 className="text-xl font-bold text-primary">
            HireFlow
          </h1>

          <p className="text-xs text-text-secondary">
            Company Portal
          </p>
        </div>

        <button
          type="button"
          onClick={() => setIsSidebarOpen(true)}
          aria-label="Open menu"
          className="rounded-lg p-2 text-text-secondary transition hover:bg-background"
        >
          <svg
            xmlns="http://www.w3.org/2000/svg"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            className="h-6 w-6"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M3.75 6.75h16.5M3.75 12h16.5M3.75 17.25h16.5"
            />
          </svg>
        </button>
      </header>

      {/* Mobile Sidebar */}
      {isSidebarOpen && (
        <div className="fixed inset-0 z-50 lg:hidden">
          {/* Overlay */}
          <button
            type="button"
            aria-label="Close menu"
            onClick={() => setIsSidebarOpen(false)}
            className="absolute inset-0 bg-black/40"
          />

          {/* Drawer */}
          <div className="absolute left-0 top-0 h-full w-72 bg-surface shadow-xl">
            <div className="flex h-full flex-col">
              {/* Mobile Brand */}
              <div className="flex items-center justify-between border-b border-border p-6">
                <div>
                  <h1 className="text-2xl font-bold text-primary">
                    HireFlow
                  </h1>

                  <p className="mt-1 text-sm text-text-secondary">
                    Company Portal
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => setIsSidebarOpen(false)}
                  aria-label="Close menu"
                  className="rounded-lg p-2 text-text-secondary transition hover:bg-background"
                >
                  <svg
                    xmlns="http://www.w3.org/2000/svg"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    className="h-5 w-5"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="M6 18L18 6M6 6l12 12"
                    />
                  </svg>
                </button>
              </div>

              {/* Mobile Navigation */}
              <div className="flex-1 p-4">
                <DashboardSidebar
                  onNavigate={() => setIsSidebarOpen(false)}
                  mobile
                />
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Main Content */}
      <main className="min-h-screen lg:ml-72">
        {/* Desktop Top Header */}
        <header className="sticky top-0 z-40 hidden h-[92px] items-center justify-between border-b border-border bg-surface px-8 lg:flex">
          {/* Page Title */}
          <div>
            <h2 className="text-lg font-semibold text-text">
              {title}
            </h2>

            <p className="mt-1 text-sm text-text-secondary">
              {subtitle}
            </p>
          </div>

          {/* Right Side */}
          <div className="flex items-center gap-4">

            {/* Notification */}
            <div className="relative">
              <button
                type="button"
                aria-label="Notifications"
                onClick={() =>
                  setIsNotificationOpen(
                    (previous) => !previous
                  )
                }
                className="relative flex h-11 w-11 items-center justify-center rounded-xl border border-border bg-surface text-text-secondary transition hover:bg-background"
              >
                <svg
                  xmlns="http://www.w3.org/2000/svg"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.7"
                  className="h-5 w-5"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M14.857 17.082a23.848 23.848 0 005.454-1.31A8.967 8.967 0 0118 9.75V9a6 6 0 00-12 0v.75a8.967 8.967 0 01-2.31 6.022c1.71.614 3.524 1.072 5.454 1.31m5.713 0a24.255 24.255 0 01-5.713 0m5.713 0a3 3 0 11-5.713 0"
                  />
                </svg>

                {unreadCount > 0 && (
                  <span className="absolute -right-1 -top-1 flex min-h-5 min-w-5 items-center justify-center rounded-full bg-error px-1 text-[10px] font-semibold text-white">
                    {unreadCount > 99
                      ? "99+"
                      : unreadCount}
                  </span>
                )}
              </button>

              {/* Notification Panel */}
              {isNotificationOpen && (
                <CompanyNotificationPanel
                  onClose={() =>
                    setIsNotificationOpen(false)
                  }
                  onUnreadCountChange={changeUnreadCount}
                />
              )}
            </div>

            {/* Company Account */}
            <div className="relative">
              <button
                type="button"
                onClick={() =>
                  setIsAccountMenuOpen(
                    (previous) => !previous
                  )
                }
                className="flex items-center gap-3 rounded-xl border border-border bg-surface px-3 py-2 transition hover:bg-background"
              >
                {/* Company Logo */}
                <CompanyProfileAvatar companyProfile={companyProfile} />

                {/* Company Name */}
                <div className="text-left">
                  <p className="text-sm font-semibold text-text">
                    {companyProfile?.company_name ||
                      "Company"}
                  </p>

                  <p className="text-xs text-text-secondary">
                    Company Account
                  </p>
                </div>

                {/* Dropdown Icon */}
                <svg
                  xmlns="http://www.w3.org/2000/svg"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.7"
                  className={`h-4 w-4 text-text-secondary transition-transform ${
                    isAccountMenuOpen
                      ? "rotate-180"
                      : ""
                  }`}
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M6 9l6 6 6-6"
                  />
                </svg>
              </button>

              {/* Account Dropdown */}
              {isAccountMenuOpen && (
                <div className="absolute right-0 top-full z-50 mt-3 w-64 overflow-hidden rounded-2xl border border-border bg-surface p-2 shadow-xl">
                  {/* Settings */}
                  <button
                    type="button"
                    onClick={handleSettingsClick}
                    className="flex w-full items-center rounded-xl px-3 py-3 text-left text-sm font-medium text-text transition hover:bg-background"
                  >
                    Settings
                  </button>

                  {/* Logout */}
                  <button
                    type="button"
                    onClick={handleLogoutClick}
                    className="flex w-full items-center rounded-xl px-3 py-3 text-left text-sm font-medium text-error transition hover:bg-error/10"
                  >
                    Logout
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        {/* Page Content */}
        <section className="px-5 py-7 sm:px-8 sm:py-8">
          <div className="mx-auto w-full max-w-[1500px]">
            {children}
          </div>
        </section>
      </main>
    </div>
  );
}

export default CompanyDashboardLayout;