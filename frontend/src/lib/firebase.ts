import { getApp, getApps, initializeApp } from "firebase/app";
import {
  browserLocalPersistence,
  browserSessionPersistence,
  connectAuthEmulator,
  getAuth,
  indexedDBLocalPersistence,
  initializeAuth,
  type Auth,
} from "firebase/auth";
import type { Firestore } from "firebase/firestore";

const app = getApps().length
  ? getApp()
  : initializeApp({
      apiKey: process.env.NEXT_PUBLIC_FIREBASE_API_KEY,
      authDomain: process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN,
      projectId: process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID,
      storageBucket: process.env.NEXT_PUBLIC_FIREBASE_STORAGE_BUCKET,
      messagingSenderId: process.env.NEXT_PUBLIC_FIREBASE_MESSAGING_SENDER_ID,
      appId: process.env.NEXT_PUBLIC_FIREBASE_APP_ID,
    });

/**
 * getAuth() with the same persistence, minus its popup/redirect resolver. With a resolver attached, Safari and mobile
 * browsers load Firebase's sign-in iframe from the auth domain on every page load and wait for it before reporting
 * the signed-in user, which holds up everything that waits on auth (the nav, every signed-in page). Waypoint signs
 * in with popups only, so the two popup calls pass browserPopupRedirectResolver themselves (AuthContext, reauth).
 */
function createAuth(): Auth {
  // On the server there is nothing to persist to; getAuth picks the in-memory default there.
  if (typeof window === "undefined") return getAuth(app);
  try {
    return initializeAuth(app, {
      persistence: [indexedDBLocalPersistence, browserLocalPersistence, browserSessionPersistence],
    });
  } catch {
    // Already initialized (a hot reload re-ran this module): reuse that instance.
    return getAuth(app);
  }
}

export const auth = createAuth();

// Local dev against the Firebase Auth emulator, e.g. NEXT_PUBLIC_FIREBASE_AUTH_EMULATOR_HOST=127.0.0.1:9099.
const emulatorHost = process.env.NEXT_PUBLIC_FIREBASE_AUTH_EMULATOR_HOST;
if (emulatorHost && !auth.emulatorConfig) {
  connectAuthEmulator(auth, `http://${emulatorHost}`, { disableWarnings: true });
}

let firestore: Promise<Firestore> | null = null;

/**
 * The Firestore client, loaded on first use so the SDK only ships to pages that listen to a trip's live state
 * (browsers read only trips/{id}/live and presence; see firestore.rules). Against the Firestore emulator when
 * NEXT_PUBLIC_FIREBASE_FIRESTORE_EMULATOR_HOST is set, e.g. 127.0.0.1:8080.
 */
export function getFirestoreDb(): Promise<Firestore> {
  firestore ??= import("firebase/firestore").then(({ connectFirestoreEmulator, getFirestore, setLogLevel }) => {
    // The listeners' stream drops whenever the network does (sleep, a new wifi, an ad blocker) and the SDK reconnects
    // on its own, warning "WebChannelConnection RPC 'Listen' stream ... transport errored" each time. Real failures
    // (permission denied, a listener giving up) still reach the listeners' error callbacks and are logged as errors.
    setLogLevel("error");
    const db = getFirestore(app);
    const host = process.env.NEXT_PUBLIC_FIREBASE_FIRESTORE_EMULATOR_HOST;
    if (host) {
      const [hostname, port] = host.split(":");
      connectFirestoreEmulator(db, hostname, Number(port));
    }
    return db;
  });
  return firestore;
}
