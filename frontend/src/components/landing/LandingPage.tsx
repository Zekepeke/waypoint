import "@/app/landing.css";
import AccountDeletedNotice from "@/components/account/AccountDeletedNotice";
import AuthModal, { type AuthMode } from "@/components/auth/AuthModal";
import SiteFooter from "@/components/SiteFooter";
import LandingStage from "@/components/landing/LandingStage";
import PhotoCredits from "@/components/landing/PhotoCredits";

/** The public landing page. `auth` opens the login or create-account modal over it. */
export default function LandingPage({ auth }: { auth?: AuthMode }) {
  return (
    <>
      <AccountDeletedNotice />
      <LandingStage />
      <SiteFooter />
      <PhotoCredits />
      {auth && <AuthModal initialMode={auth} />}
    </>
  );
}
