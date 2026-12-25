import { useState } from "react";
import { Menu } from "lucide-react";

import AdminPageShell from "../../components/admin/dashboard/AdminPageShell";
import CompanyPaymentHistory from "../../components/company/subscription/CompanyPaymentHistory";

function SubscriptionHistory() {
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);

  return (
    <AdminPageShell
      mobileSidebarOpen={mobileSidebarOpen}
      onMobileSidebarClose={() => setMobileSidebarOpen(false)}
    >
      <div className="mx-auto max-w-7xl">
        <div className="mb-4 flex justify-end md:hidden">
          <button
            type="button"
            onClick={() => setMobileSidebarOpen(true)}
            aria-expanded={mobileSidebarOpen}
            aria-controls="admin-sidebar-navigation"
            className="inline-flex min-h-10 items-center justify-center gap-2 rounded-xl border border-border bg-surface px-4 py-2 text-sm font-semibold text-primary"
          >
            <Menu aria-hidden="true" size={17} />
            Menu
          </button>
        </div>
        <CompanyPaymentHistory adminView />
      </div>
    </AdminPageShell>
  );
}

export default SubscriptionHistory;
