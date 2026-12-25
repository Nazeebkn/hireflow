import { useEffect, useState } from "react";

import CompanyDashboardLayout from "../../components/company/dashboard/CompanyDashboardLayout";
import CompanyPaymentHistory from "../../components/company/subscription/CompanyPaymentHistory";
import { getCompanyProfile } from "../../services/company/companyService";

function CompanySubscriptionHistory() {
  const [companyProfile, setCompanyProfile] = useState(null);

  useEffect(() => {
    let cancelled = false;

    getCompanyProfile()
      .then((profile) => {
        if (!cancelled) {
          setCompanyProfile(profile);
        }
      })
      .catch((error) => {
        console.error("Failed to load company profile:", error);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <CompanyDashboardLayout
      title="Subscription"
      subtitle="Review your company's subscription and AI credit transactions."
      companyProfile={companyProfile}
    >
      <CompanyPaymentHistory companyHistoryView />
    </CompanyDashboardLayout>
  );
}

export default CompanySubscriptionHistory;
