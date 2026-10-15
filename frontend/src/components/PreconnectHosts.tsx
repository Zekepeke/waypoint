"use client";

import ReactDOM from "react-dom";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

/**
 * Opens connections to the hosts every trip page needs (the API, place photos and map images) while the page is
 * still loading, so the first request to each skips the DNS, TCP and TLS round trips.
 */
export default function PreconnectHosts() {
  ReactDOM.preconnect(API_BASE_URL, { crossOrigin: "anonymous" });
  ReactDOM.preconnect("https://thumb.wikimedia.org");
  ReactDOM.preconnect("https://upload.wikimedia.org");
  ReactDOM.preconnect("https://api.mapbox.com");
  return null;
}
