import { createClient } from "@/lib/supabase/server";
import { createSupabaseAdmin } from "@/lib/supabase-admin";
import { approveDesktopLogin, validState } from "@/lib/desktop-login";
import { DesktopReturn } from "./desktop-return";

/** Desktop sign-in continuation: /account?desktop_link=<opaque-state>.
 *
 * Server component: when the visitor is authenticated, the pending login is
 * claimed AUTOMATICALLY during render — no buttons, no state to copy, no
 * codes. Unauthenticated visitors never reach this component (the page
 * redirects them to login with the link preserved).
 */
export async function DesktopHandoff({ state }: { state: string }) {
  if (!validState(state)) {
    return <main><section className="account shell">
      <p className="section-index">DESKTOP SIGN-IN</p>
      <h1>Invalid sign-in link.</h1>
      <p role="status">In the CLPZ app, choose “Continue in browser” again to get a fresh link.</p>
    </section></main>;
  }
  const supabase = await createClient();
  const { data: { user } } = await supabase.auth.getUser();
  if (!user?.email) {
    return <main><section className="account shell">
      <p className="section-index">DESKTOP SIGN-IN</p>
      <h1>Sign in required.</h1>
      <p role="status">Sign in, then return here to finish connecting the app.</p>
    </section></main>;
  }
  const admin = createSupabaseAdmin();
  const result = await approveDesktopLogin(admin, state, user.email, user.id);
  if (!result.ok) {
    return <main><section className="account shell">
      <p className="section-index">DESKTOP SIGN-IN</p>
      <h1>Sign-in handoff unavailable.</h1>
      <p role="status">Please return to the CLPZ app and try again.</p>
    </section></main>;
  }
  return <main><section className="account shell">
    <p className="section-index">DESKTOP SIGN-IN</p>
    <h1>Signing you in to CLPZ…</h1>
    <DesktopReturn />
  </section></main>;
}
