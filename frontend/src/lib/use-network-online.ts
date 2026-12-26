"use client";

import { useEffect, useRef, useState } from "react";

const PROBE_URL = "https://cwcfinal23simulatorapi.onrender.com/health";

/**
 * Tracks genuine internet reachability.
 * Requires 2 consecutive probe failures (4s timeout) to mark offline when
 * `navigator.onLine` is still true (e.g., Windows with Docker virtual NICs),
 * preventing false disconnects on brief Render latency spikes.
 */
export function useNetworkOnline(): boolean {
  const [online, setOnline] = useState<boolean>(true);
  const consecutiveFailuresRef = useRef(0);

  useEffect(() => {
    let active = true;

    async function probe() {
      if (typeof navigator !== "undefined" && !navigator.onLine) {
        consecutiveFailuresRef.current = 2;
        if (active) setOnline(false);
        return;
      }
      const controller = new AbortController();
      const timer = window.setTimeout(() => controller.abort(), 4000);
      try {
        await fetch(PROBE_URL, {
          method: "HEAD",
          mode: "no-cors",
          cache: "no-store",
          signal: controller.signal,
        });
        consecutiveFailuresRef.current = 0;
        if (active) setOnline(true);
      } catch {
        consecutiveFailuresRef.current += 1;
        if (active && consecutiveFailuresRef.current >= 2) {
          setOnline(false);
        }
      } finally {
        window.clearTimeout(timer);
      }
    }

    const handleOnline = () => {
      consecutiveFailuresRef.current = 0;
      void probe();
    };
    const handleOffline = () => {
      consecutiveFailuresRef.current = 2;
      if (active) setOnline(false);
    };

    if (typeof navigator !== "undefined" && !navigator.onLine) {
      setOnline(false);
    } else {
      void probe();
    }

    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void probe();
      }
    }, 3000);

    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    window.addEventListener("focus", handleOnline);

    return () => {
      active = false;
      window.clearInterval(interval);
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
      window.removeEventListener("focus", handleOnline);
    };
  }, []);

  return online;
}
