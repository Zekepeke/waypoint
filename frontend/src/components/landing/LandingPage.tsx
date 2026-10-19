import "@/app/landing.css";
import AccountDeletedNotice from "@/components/account/AccountDeletedNotice";
import AuthModal, { type AuthMode } from "@/components/auth/AuthModal";
import SiteFooter from "@/components/SiteFooter";
import { INTRO_DECISION_SCRIPT } from "@/components/landing/intro";
import LandingNav from "@/components/landing/LandingNav";
import LandingStage from "@/components/landing/LandingStage";

/** The public landing page. `auth` opens the login or create-account modal over it. */
export default function LandingPage({ auth }: { auth?: AuthMode }) {
  return (
    <>
      {/* Must run before the stage markup paints; see INTRO_DECISION_SCRIPT. */}
      <script dangerouslySetInnerHTML={{ __html: INTRO_DECISION_SCRIPT }} />
      <AccountDeletedNotice />
      <LandingNav />
      <LandingStage />
      <SiteFooter />
      {auth && <AuthModal initialMode={auth} />}
    </>
  );
}
