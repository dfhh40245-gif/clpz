"use client";

import { FormEvent, useState } from "react";
import { validSecret } from "@/lib/cloud-device";

export function DesktopLoginClaim({ state }: { state: string }) {
  const [done, setDone] = useState(false);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function approve(event: FormEvent) {
    event.preventDefault(); setBusy(true); setMessage("");
    try {
      const response = await fetch("/api/desktop-login/claim", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ state }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Could not approve this sign-in.");
      setDone(true);
      setMessage("Signed in — return to the CLPZ app. It will continue automatically.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not approve this sign-in.");
    } finally { setBusy(false); }
  }

  if (!validSecret(state)) {
    return <section className="account-panel"><div><small>DESKTOP SIGN-IN</small><h2>Invalid sign-in link</h2>
      <p role="status">This desktop sign-in link is malformed. In the CLPZ app, choose “Continue in browser” again to get a fresh link.</p>
    </div></section>;
  }

  return <section className="account-panel"><div><small>DESKTOP SIGN-IN</small><h2>Connect this desktop app?</h2>
    {!done
      ? <form className="auth-form" onSubmit={approve}>
          <p>Your desktop app asked to sign in as this website account. Approve only if you just chose “Continue in browser” in the app.</p>
          <button className="auth-submit" type="submit" disabled={busy}>{busy ? "Approving…" : "Approve desktop sign-in"}</button>
        </form>
      : <p role="status">Signed in — return to the CLPZ app. It will continue automatically.</p>}
    {message && !done && <p role="status">{message}</p>}
  </div></section>;
}
