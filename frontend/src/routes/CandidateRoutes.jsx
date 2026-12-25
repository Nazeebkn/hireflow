import { Route } from "react-router-dom";

import ProfileCompletion from "../pages/candidate/ProfileCompletion";
import CandidateDashboard from "../pages/candidate/CandidateDashboard";
import Jobs from "../pages/candidate/Jobs";
import CandidateJobDetails from "../pages/candidate/CandidateJobDetails";
import MyApplications from "../pages/candidate/MyApplications";
import CandidateApplicationDetail from "../pages/candidate/CandidateApplicationDetail";
import CandidateProfile from "../pages/candidate/CandidateProfile";
import CandidateSettings from "../pages/candidate/settings/CandidateSettings";
import AIInterviewPage from "../pages/candidate/ai-interview/AIInterviewPage";
import AIInterviewSession from "../pages/candidate/ai-interview/AIInterviewSession";
import HRInterviewRoom from "../pages/shared/hr-interview/HRInterviewRoom";
import { CandidateNotificationProvider } from "../components/candidate/notification/CandidateNotificationContext";

function CandidateRoutes() {
  return (
    <Route
      path="/candidate"
      element={<CandidateNotificationProvider />}
    >

      <Route
        path="profile-completion"
        element={<ProfileCompletion />}
      />

      <Route
        path="dashboard"
        element={<CandidateDashboard />}
      />

      <Route
        path="jobs"
        element={<Jobs />}
      />

      <Route
        path="jobs/:jobId"
        element={<CandidateJobDetails />}
      />

      <Route
        path="applications"
        element={<MyApplications />}
      />

      <Route
        path="applications/:applicationId"
        element={<CandidateApplicationDetail />}
      />

      <Route
          path="hr-interviews/:interviewId/room"
          element={<HRInterviewRoom showCandidateNotifications />}
      />

      <Route
        path="profile"
        element={<CandidateProfile />}
      />

      <Route
        path="settings"
        element={<CandidateSettings />}
      />
      {/* Verification is routed outside candidate providers in AppRoutes. */}

      <Route
        path="interviews/:interviewId"
        element={<AIInterviewPage />}
      />

      <Route
          path="interviews/:interviewId/session"
          element={<AIInterviewSession />}
      />




    </Route>
  );
}


export default CandidateRoutes;