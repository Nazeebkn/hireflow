import { Route } from "react-router-dom";
import ProtectedRoute from "./ProtectedRoute";
import CompanySubscriptionHistory from "../pages/company/CompanySubscriptionHistory";
import CompanySubscriptionPlans from "../pages/company/CompanySubscriptionPlans";

import CompanyProfileCompletion from "../pages/company/CompanyProfileCompletion";
import PendingApproval from "../pages/company/PendingApproval";
import CompanyRejected from "../pages/company/CompanyRejected";
import CompanyDashboard from "../pages/company/CompanyDashboard";
import Jobs from "../pages/company/Jobs";
import JobDetails from "../pages/company/JobDetails";
import JobEdit from "../pages/company/JobEdit";
import CompanyApplications from "../pages/company/CompanyApplications";
import CompanyApplicationDetail from "../pages/company/CompanyApplicationDetail";
import JobCandidates from "../pages/company/JobCandidates";
import CompanySettings from "../pages/company/Settings/CompanySettings";
import CompanyHRInterviews from "../pages/company/CompanyHRInterviews";
import HRInterviewRoom from "../pages/shared/hr-interview/HRInterviewRoom";

function CompanyRoutes() {
  return (
    <>
      <Route
        path="/company/profile-completion"
        element={<CompanyProfileCompletion />}
      />

      <Route
        path="/company/pending-approval"
        element={<PendingApproval />}
      />

      <Route
        path="/company/rejected"
        element={<CompanyRejected />}
      />

      <Route
        path="/company/dashboard"
        element={<CompanyDashboard />}
      />

      <Route element={<ProtectedRoute allowedRole="COMPANY" />}>
        <Route
          path="/company/subscription"
          element={<CompanySubscriptionPlans />}
        />
        <Route
          path="/company/subscription/history"
          element={<CompanySubscriptionHistory />}
        />
      </Route>

      <Route
        path="/company/jobs"
        element={<Jobs />}
      />

      <Route
        path="/company/jobs/:id"
        element={<JobDetails />}
      />

      <Route
        path="/company/jobs/:id/edit"
        element={<JobEdit />}
      />

      <Route
        path="/company/applications"
        element={<CompanyApplications />}
      />

      <Route
        path="/company/applications/:applicationId"
        element={<CompanyApplicationDetail />}
      />

      <Route
        path="/company/jobs/:jobId/candidates"
        element={<JobCandidates />}
      />

      <Route
        path="/company/settings"
        element={<CompanySettings />}
      />

      <Route
        path="/company/hr-interviews"
        element={<CompanyHRInterviews />}
      />

      <Route
          path="/company/hr-interviews/:interviewId/room"
          element={<HRInterviewRoom />}
      />


    </>
  );
}

export default CompanyRoutes;