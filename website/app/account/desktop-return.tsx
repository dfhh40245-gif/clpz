"use client";

import { useEffect, useState } from "react";

/** After the server claims the desktop login, attempt to bring the
 * installed app forward via its registered protocol, then leave a minimal
 * manual fallback. No tokens or credentials ever appear here — the desktop
 * completes authentication through its polling handoff.
 */
export function DesktopReturn() {
  const [attempted, setAttempted] = useState(false);
  useEffect(() => {
    if (attempted) return;
    setAttempted(true);
    try {
      window.location.href = "clpz://signin";
    } catch { /* The fallback text below covers protocol-less browsers. */ }
  }, [attempted]);
  return <p role="status">You&apos;re signed in. Return to CLPZ.</p>;
}
