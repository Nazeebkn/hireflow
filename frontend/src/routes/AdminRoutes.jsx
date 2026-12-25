import { Route } from "react-router-dom";

import ProtectedRoute from "./ProtectedRoute";

import Dashboard from "../pages/admin/Dashboard";
import PendingCompanies from "../pages/admin/PendingCompanies";
import PendingCompanyDetails from "../pages/admin/PendingCompanyDetails";
import Companies from "../pages/admin/Companies";
import CompanyDetails from "../pages/admin/CompanyDetails";
import Candidates from "../pages/admin/Candidates";
import CandidateDetails from "../pages/admin/CandidateDetails";
import CandidateApplicationWorkspace from "../pages/admin/CandidateApplicationWorkspace";
import AdminJobDetails from "../pages/admin/AdminJobDetails";
import SubscriptionPlans from "../pages/admin/SubscriptionPlans";
import AllCompanySubscriptions from "../pages/admin/AllCompanySubscriptions";
import SubscriptionAnalytics from "../pages/admin/SubscriptionAnalytics";
import SubscriptionHistory from "../pages/admin/SubscriptionHistory";

function AdminRoutes() {
  return (
    <Route
      path="/admin"
      element={
        <ProtectedRoute allowedRole="ADMIN" />
      }
    >
      <Route
        path="dashboard"
        element={<Dashboard />}
      />

      <Route
        path="pending-companies"
        element={<PendingCompanies />}
      />

      <Route
        path="pending-companies/:companyId"
        element={<PendingCompanyDetails />}
      />

      <Route
        path="companies"
        element={<Companies />}
      />

      <Route
        path="companies/:companyId"
        element={<CompanyDetails />}
      />

      <Route
        path="candidates"
        element={<Candidates />}
      />

      <Route
        path="candidates/:candidateId"
        element={<CandidateDetails />}
      />

      <Route
        path="candidates/:candidateId/applications"
        element={<CandidateApplicationWorkspace />}
      />

      <Route
        path="subscriptions"
        element={<SubscriptionPlans />}
      />

      {(
        <Route
          path="subscriptions/all-company-subscriptions"
          element={<AllCompanySubscriptions />}
        />
      )}
      {(
        <Route
          path="subscriptions/analytics"
          element={<SubscriptionAnalytics />}
        />
      )}
      <Route
        path="subscriptions/history"
        element={<SubscriptionHistory />}
      />

      <Route
        path="/admin/companies/:companyId/jobs/:jobId"
        element={<AdminJobDetails />}
      />

    </Route>  
  );
}

export default AdminRoutes;