import "@/app/landing.css";
import AccountDeletedNotice from "@/components/account/AccountDeletedNotice";
import AuthModal, { type AuthMode } from "@/components/auth/AuthModal";
import SiteHeader from "@/components/SiteHeader";
import SiteFooter from "@/components/SiteFooter";
import Browse from "@/components/landing/Browse";
import HowItWorks from "@/components/landing/HowItWorks";
import GroupTrips from "@/components/landing/GroupTrips";
import ClosingCta from "@/components/landing/ClosingCta";

/** The public landing page. `auth` opens the login or create-account modal over it. */
export default function LandingPage({ auth }: { auth?: AuthMode }) {
  return (
    <>
      <AccountDeletedNotice />
      <SiteHeader />
      <main>
        <Browse />
        <HowItWorks />
        <GroupTrips />
        <ClosingCta />
      </main>
      <SiteFooter />
      {auth && <AuthModal initialMode={auth} />}
    </>
  );
}
