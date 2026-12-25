
import ProfileCompletionFooter from "../../components/candidate/profile-completion/ProfileCompletionFooter";
import CompanyProfileCard from "../../components/company/profile/CompanyProfileCard";
import CompanyProfileHeader from "../../components/company/profile/CompanyProfileHeader";

function CompanyProfileCompletion() {
  return (
    <div className="min-h-screen flex flex-col bg-background">
      <header className="border-b border-border px-6 py-4">
     <h1 className="text-2xl font-bold text-primary">
  HireFlow
</h1>
      </header>

      <main className="flex-1 flex items-center justify-center px-6 py-10">
        <div className="w-full max-w-3xl">
          <CompanyProfileHeader />
          <CompanyProfileCard />
        </div>
      </main>

      <ProfileCompletionFooter />
    </div>
  );
}

export default CompanyProfileCompletion;
