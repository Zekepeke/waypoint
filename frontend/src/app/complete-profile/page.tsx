"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useAuth } from "@/context/AuthContext";
import { routes } from "@/lib/routes";

// Placeholder: the real username screen is a later task.
export default function CompleteProfilePage() {
  const { firebaseUser, loading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !firebaseUser) router.replace(routes.login);
  }, [loading, firebaseUser, router]);

  if (loading || !firebaseUser) {
    return (
      <div role="status" aria-live="polite" className="wp-body-sm" style={{ padding: "4rem 1rem", textAlign: "center" }}>
        Loading...
      </div>
    );
  }

  return (
    <main style={{ padding: "4rem 1rem", textAlign: "center" }}>
      <p>Choose a username - coming soon</p>
    </main>
  );
}
