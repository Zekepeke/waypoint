"use client";

import ReactDOM from "react-dom";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

/**
 * Opens connections to the hosts every trip page needs (the API, place photos and map images) while the page is
 * still loading, so the first request to each skips the DNS, TCP and TLS round trips. Firebase Auth's hosts come
 * first: on every load it checks the saved sign-in with Google (and refreshes an expired token) before anything that
 * waits on auth can start.
 */
export default function PreconnectHosts() {
  ReactDOM.preconnect("https://identitytoolkit.googleapis.com", { crossOrigin: "anonymous" });
  ReactDOM.preconnect("https://securetoken.googleapis.com", { crossOrigin: "anonymous" });
  ReactDOM.preconnect(API_BASE_URL, { crossOrigin: "anonymous" });
  ReactDOM.preconnect("https://thumb.wikimedia.org");
  ReactDOM.preconnect("https://upload.wikimedia.org");
  ReactDOM.preconnect("https://api.mapbox.com");
  return null;
}
