import { useState } from "react";
import { Bell } from "lucide-react";

import CandidateNotificationPanel from "./CandidateNotificationPanel";
import { useCandidateNotifications } from "./candidateNotificationState";

function CandidateNotificationButton({ variant = "default" }) {
  const [showNotifications, setShowNotifications] = useState(false);
  const { unreadCount, changeUnreadCount } = useCandidateNotifications();

  const buttonClassName =
    variant === "dark"
      ? "relative flex h-11 w-11 items-center justify-center rounded-xl border border-white/10 bg-gray-900 text-gray-300 transition hover:bg-gray-800 hover:text-white"
      : "relative flex h-11 w-11 items-center justify-center rounded-xl border border-border bg-surface text-text-secondary transition hover:bg-background hover:text-text";

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setShowNotifications((previous) => !previous)}
        className={buttonClassName}
        aria-label={
          unreadCount > 0
            ? `Notifications, ${unreadCount} unread`
            : "Notifications"
        }
        aria-expanded={showNotifications}
      >
        <Bell size={20} />
        {unreadCount > 0 && (
          <span className="absolute -right-1 -top-1 flex min-h-5 min-w-5 items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-semibold text-white">
            {unreadCount > 99 ? "99+" : unreadCount}
          </span>
        )}
      </button>

      {showNotifications && (
        <CandidateNotificationPanel
          onClose={() => setShowNotifications(false)}
          onUnreadCountChange={changeUnreadCount}
        />
      )}
    </div>
  );
}

export default CandidateNotificationButton;
