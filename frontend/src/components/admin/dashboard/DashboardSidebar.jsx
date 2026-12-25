
import { useState } from "react";
import { NavLink, useLocation } from "react-router-dom";

import {
  LayoutDashboard,
  Building2,
  Building,
  Users,
  CreditCard,
  LogOut,
  X,
  Loader2,
  AlertCircle,
  BarChart3,
  ChevronDown,
} from "lucide-react";

import { logout } from "../../../services/api";

const sidebarItems = [
  {
    label: "Dashboard",
    icon: LayoutDashboard,
    path: "/admin/dashboard",
  },
  {
    label: "Pending Companies",
    icon: Building2,
    path: "/admin/pending-companies",
  },
  {
    label: "Companies",
    icon: Building,
    path: "/admin/companies",
  },
  {
    label: "Candidates",
    icon: Users,
    path: "/admin/candidates",
  },
  {
    label: "Subscriptions",
    icon: CreditCard,
    path: "/admin/subscriptions",
  },
  // {
  //   label: "Settings",
  //   icon: Settings,
  //   path: "/admin/settings",
  // },
];

function DashboardSidebar({ mobileSidebarOpen, onMobileClose }) {
  const isMobileSidebarControlled =
    typeof mobileSidebarOpen === "boolean";
  const mobileSidebarVisibilityClass = isMobileSidebarControlled
    ? mobileSidebarOpen
      ? "translate-x-0"
      : "-translate-x-full"
    : "";
  const [showLogoutModal, setShowLogoutModal] = useState(false);
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [subscriptionsOpen, setSubscriptionsOpen] = useState(false);
  const location = useLocation();
  const subscriptionsSubmenuActive = location.pathname.startsWith(
    "/admin/subscriptions/"
  );
  const subscriptionsExpanded =
    subscriptionsOpen || subscriptionsSubmenuActive;

  const handleLogoutClick = () => {
    setShowLogoutModal(true);
  };

  const handleCancelLogout = () => {
    if (isLoggingOut) return;

    setShowLogoutModal(false);
  };

  const handleConfirmLogout = () => {
    setIsLoggingOut(true);

    setTimeout(() => {
      logout();
    }, 2000);
  };

  return (
    <>
      {mobileSidebarOpen === true && (
        <button
          type="button"
          aria-label="Close admin navigation"
          onClick={onMobileClose}
          className="fixed inset-0 z-30 bg-black/30 md:hidden"
        />
      )}
      {(
        <aside
          id="admin-sidebar-navigation"
          className={`fixed left-0 top-0 z-40 flex h-screen w-72 flex-col border-r border-border bg-surface transition-transform duration-200 md:translate-x-0 ${mobileSidebarVisibilityClass}`}
        >
        {/* LOGO */}
        <div className="border-b border-border p-6">
          <h1 className="text-2xl font-bold text-primary">
            HireFlow
          </h1>

          <p className="mt-1 text-sm text-text-secondary">
            Admin Portal
          </p>
        </div>

        {/* NAVIGATION */}
        <nav className="flex-1 space-y-2 overflow-y-auto p-4">
          {sidebarItems.map((item) => {
            const Icon = item.icon;

            if (item.label === "Subscriptions") {
              return (
                <div key={item.path} className="space-y-1">
                  <NavLink
                    to={item.path}
                    end
                    aria-expanded={subscriptionsExpanded}
                    aria-controls="admin-subscriptions-submenu"
                    onClick={() => {
                      setSubscriptionsOpen(!subscriptionsExpanded);
                      onMobileClose?.();
                    }}
                    className={({ isActive }) =>
                      `flex items-center gap-3 rounded-xl px-4 py-3 transition ${
                        isActive || subscriptionsSubmenuActive
                          ? "bg-primary text-white"
                          : "text-text-secondary hover:bg-background"
                      }`
                    }
                  >
                    <Icon size={20} />
                    <span className="font-medium">{item.label}</span>
                    <ChevronDown
                      aria-hidden="true"
                      className={`ml-auto transition-transform ${
                        subscriptionsExpanded ? "rotate-180" : ""
                      }`}
                      size={17}
                    />
                  </NavLink>

                  {subscriptionsExpanded && (
                    <div
                      id="admin-subscriptions-submenu"
                      className="ml-5 space-y-1 border-l border-border py-1 pl-3"
                    >
                      <NavLink
                        to="/admin/subscriptions/all-company-subscriptions"
                        onClick={onMobileClose}
                        className={({ isActive }) =>
                          `block rounded-lg px-3 py-2 text-sm transition ${
                            isActive
                              ? "bg-primary/10 font-semibold text-primary"
                              : "text-text-secondary hover:bg-background hover:text-text"
                          }`
                        }
                      >
                        All Company Subscriptions
                      </NavLink>
                      <NavLink
                        to="/admin/subscriptions/analytics"
                        onClick={onMobileClose}
                        className={({ isActive }) =>
                          `flex items-center gap-2 rounded-lg px-3 py-2 text-sm transition ${
                            isActive
                              ? "bg-primary/10 font-semibold text-primary"
                              : "text-text-secondary hover:bg-background hover:text-text"
                          }`
                        }
                      >
                        <BarChart3 aria-hidden="true" size={16} />
                        Subscription Analytics
                      </NavLink>
                      <NavLink
                        to="/admin/subscriptions/history"
                        onClick={onMobileClose}
                        className={({ isActive }) =>
                          `block rounded-lg px-3 py-2 text-sm transition ${
                            isActive
                              ? "bg-primary/10 font-semibold text-primary"
                              : "text-text-secondary hover:bg-background hover:text-text"
                          }`
                        }
                      >
                        History
                      </NavLink>
                    </div>
                  )}
                </div>
              );
            }

            return (
              (
                <NavLink
                  key={item.path}
                  to={item.path}
                  onClick={onMobileClose}
                  className={({ isActive }) =>
                    `flex items-center gap-3 rounded-xl px-4 py-3 transition ${
                      isActive
                        ? "bg-primary text-white"
                        : "text-text-secondary hover:bg-background"
                    }`
                  }
                >
                  <Icon size={20} />

                  <span className="font-medium">{item.label}</span>
                </NavLink>
              )
            );
          })}
        </nav>

        {/* LOGOUT */}
        <div className="border-t border-border p-4">
          <button
            type="button"
            onClick={handleLogoutClick}
            className="flex w-full items-center gap-3 rounded-xl px-4 py-3 text-text-secondary transition hover:bg-red-50 hover:text-red-600"
          >
            <LogOut size={20} />

            <span className="font-medium">
              Logout
            </span>
          </button>
        </div>
        </aside>
      )}

      {/* LOGOUT CONFIRMATION MODAL */}
      {showLogoutModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl border border-border bg-surface p-6 shadow-2xl">
            {/* MODAL HEADER */}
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
                  onClick={handleCancelLogout}
                  className="rounded-lg p-1.5 text-text-secondary transition hover:bg-background hover:text-text"
                >
                  <X size={20} />
                </button>
              )}
            </div>

            {/* MODAL CONTENT */}
            {!isLoggingOut ? (
              <>
                <p className="mt-5 text-sm leading-6 text-text-secondary">
                  Are you sure you want to logout from your HireFlow
                  admin account?
                </p>

                {/* MODAL ACTIONS */}
                <div className="mt-6 flex justify-end gap-3">
                  <button
                    type="button"
                    onClick={handleCancelLogout}
                    className="rounded-xl border border-border px-5 py-2.5 text-sm font-medium text-text transition hover:bg-background"
                  >
                    Cancel
                  </button>

                  <button
                    type="button"
                    onClick={handleConfirmLogout}
                    className="rounded-xl bg-primary px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-primary/90"
                  >
                    Logout
                  </button>
                </div>
              </>
            ) : (
              /* LOGOUT LOADING STATE */
              <div className="flex flex-col items-center justify-center py-8">
                <div className="flex h-14 w-14 items-center justify-center rounded-full bg-primary/10 text-primary">
                  <Loader2
                    size={28}
                    className="animate-spin"
                  />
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

export default DashboardSidebar;
