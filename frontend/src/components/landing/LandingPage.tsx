import "@/app/landing.css";
import AccountDeletedNotice from "@/components/account/AccountDeletedNotice";
import AuthModal, { type AuthMode } from "@/components/auth/AuthModal";
import SiteFooter from "@/components/SiteFooter";
import LandingStage from "@/components/landing/LandingStage";

/** The public landing page. `auth` opens the login or create-account modal over it. */
export default function LandingPage({ auth }: { auth?: AuthMode }) {
  return (
    <>
      <AccountDeletedNotice />
      <LandingStage />
      <SiteFooter />
      {auth && <AuthModal initialMode={auth} />}
    </>
  );
}
