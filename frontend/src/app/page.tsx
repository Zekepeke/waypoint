import "./landing.css";
import SiteHeader from "@/components/SiteHeader";
import SiteFooter from "@/components/SiteFooter";
import Browse from "@/components/landing/Browse";
import HowItWorks from "@/components/landing/HowItWorks";
import GroupTrips from "@/components/landing/GroupTrips";
import ClosingCta from "@/components/landing/ClosingCta";

export default function Home() {
  return (
    <>
      <SiteHeader />
      <main>
        <Browse />
        <HowItWorks />
        <GroupTrips />
        <ClosingCta />
      </main>
      <SiteFooter />
    </>
  );
}
