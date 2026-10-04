import Logo from "@/components/Logo";

export default function SiteFooter() {
  return (
    <footer className="wp-footer">
      <div className="wp-container site-footer-inner">
        <Logo />
        <span className="wp-caption" style={{ color: "var(--color-text-secondary)" }}>CS307 Team 10 · Purdue</span>
      </div>
    </footer>
  );
}
