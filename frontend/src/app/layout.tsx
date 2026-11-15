import type { Metadata } from "next";
import { Bricolage_Grotesque, Figtree, Space_Mono } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/context/AuthContext";
import { AUTH_HINT_SCRIPT } from "@/lib/authHintScript";
import PreconnectHosts from "@/components/PreconnectHosts";
import SiteHeader from "@/components/SiteHeader";

const bricolage = Bricolage_Grotesque({
  variable: "--font-bricolage",
  subsets: ["latin"],
});

const figtree = Figtree({
  variable: "--font-figtree",
  subsets: ["latin"],
});

const spaceMono = Space_Mono({
  variable: "--font-space-mono",
  subsets: ["latin"],
  weight: ["400", "700"],
});

export const metadata: Metadata = {
  title: "Waypoint",
  description: "Describe a trip and get an editable itinerary. Plan together with your crew.",
};

// Kept in step with THEME_KEY and the landing routes in ThemeSwitch and SiteHeader.
const THEME_SCRIPT = `try{if(["/","/login","/register"].includes(location.pathname)&&localStorage.getItem("waypoint-theme")==="dark")document.documentElement.dataset.theme="dark"}catch(e){}`;

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      // Lets Next turn off the landing page's smooth scrolling while it navigates between routes.
      data-scroll-behavior="smooth"
      className={`${bricolage.variable} ${figtree.variable} ${spaceMono.variable} h-full antialiased`}
      suppressHydrationWarning
    >
      <head>
        {/* Applies the landing page's saved day/night choice before first paint, so night never flashes light, and
            marks a returning signed-in visitor (lib/authHint) so the nav's signed-in buttons show at first paint. */}
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT + AUTH_HINT_SCRIPT }} />
      </head>
      {/* Browser extensions (Grammarly and the like) add attributes to <body> before React hydrates. */}
      <body className="min-h-full flex flex-col" suppressHydrationWarning>
        <PreconnectHosts />
        <AuthProvider>
          <SiteHeader />
          {children}
        </AuthProvider>
      </body>
    </html>
  );
}
