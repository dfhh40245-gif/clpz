import Link from "next/link";
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import { readCloudAccount } from "@/lib/cloud-account";
import { DesktopHandoff } from "./desktop-handoff";

export default async function AccountPage({ searchParams }: { searchParams: Promise<{ desktop_link?: string }> }) {
  const params = await searchParams;
  const desktopLink = typeof params.desktop_link === "string" ? params.desktop_link : "";
  const supabase = await createClient();
  const { data: { user } } = await supabase.auth.getUser();
  if (!user) redirect(desktopLink ? `/login?desktop_link=${encodeURIComponent(desktopLink)}` : "/login");
  // A desktop_link turns this page into a sign-in continuation: the claim
  // happens automatically below, with no manual state/code steps.
  if (desktopLink) return <DesktopHandoff state={desktopLink} />;
  const name = user.user_metadata?.full_name || user.user_metadata?.name || "Creator";
  let account: Awaited<ReturnType<typeof readCloudAccount>> | null = null;
  try { account = await readCloudAccount(supabase, user.id); } catch { /* Display an unavailable state. */ }
  return <main>
    <nav className="nav shell"><form action="/auth/signout" method="post"><button className="nav-signout" type="submit">Sign out</button></form></nav>
    <section className="account shell">
      <p className="section-index">YOUR ACCOUNT</p><h1>Hello, {name}.</h1><p className="account-email">{user.email}</p>
      <section className="account-panel"><div><small>PLAN</small><h2>Subscription</h2>
        {account ? <>{account.subscription ? <p>{account.subscription.plan} ({account.subscription.status})</p> : <p>No subscription</p>}
          <p>Entitlements: {account.entitlements.length ? account.entitlements.map(item => item.feature).join(", ") : "None"}</p></>
          : <p role="status">Account details are unavailable. Please try again later.</p>}
      </div></section>
      <section className="account-panel"><div><small>CREDITS</small><h2>Balance</h2>
        {account ? <p>Credits: {account.credits}</p>
          : <p role="status">Balance is unavailable. Please try again later.</p>}
      </div></section>
      <div className="account-panel"><div><small>DESKTOP APP</small><h2>CLPZ for Windows</h2><p>Download CLPZ for Windows.</p></div><a className="button primary" href="/download">Download latest <span>↓</span></a></div>
      <p><Link className="text-link account-home" href="/">← Back to the storefront</Link></p>
    </section>
  </main>;
}
