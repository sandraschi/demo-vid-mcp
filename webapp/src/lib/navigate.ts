import { useEffect } from "react";

const EVENT = "demo-vid-navigate";
const SCRIPT_KEY = "demo_vid_open_script";

/** Switch the app to another page. The pages are not routes, so this is an event App listens to. */
export function navigate(page: string) {
  window.dispatchEvent(new CustomEvent(EVENT, { detail: page }));
}

export function useNavigation(onNavigate: (page: string) => void) {
  useEffect(() => {
    const listener = (e: Event) => onNavigate((e as CustomEvent<string>).detail);
    window.addEventListener(EVENT, listener);
    return () => window.removeEventListener(EVENT, listener);
  }, [onNavigate]);
}

/** Open the Depot page filtered to one repo. */
export function openDepot(repo: string) {
  window.history.replaceState({}, "", `?repo=${encodeURIComponent(repo)}`);
  navigate("depot");
}

/** Open a script on the Generate page. */
export function openScript(repo: string, script: string) {
  sessionStorage.setItem(SCRIPT_KEY, JSON.stringify({ repo, script }));
  navigate("generate");
}

/** The script openScript() left for the Generate page. Reading it does not remove it. */
export function pendingScript(): { repo: string; script: string } | null {
  try {
    return JSON.parse(sessionStorage.getItem(SCRIPT_KEY) || "null");
  } catch {
    return null;
  }
}

export function clearPendingScript() {
  sessionStorage.removeItem(SCRIPT_KEY);
}
