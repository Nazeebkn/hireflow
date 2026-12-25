import DashboardNavbar from "./DashboardNavbar";
import DashboardSidebar from "./DashboardSidebar";

function AdminPageShell({
  children,
  mobileSidebarOpen,
  onMobileSidebarClose,
}) {
  return (
    <div className="min-h-screen bg-background">
      {(
        <DashboardSidebar
          mobileSidebarOpen={mobileSidebarOpen}
          onMobileClose={onMobileSidebarClose}
        />
      )}

      <main className="min-h-screen md:ml-72">
        <div className="fixed left-0 right-0 top-0 z-50 md:left-72">
          <DashboardNavbar />
        </div>

        <div className="min-h-screen px-4 pb-10 pt-24 sm:px-6 lg:px-8">
          {children}
        </div>
      </main>
    </div>
  );
}

export default AdminPageShell;
