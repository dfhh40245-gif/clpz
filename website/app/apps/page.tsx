import type { Metadata } from "next";
import { SiteNav } from "@/components/site-nav";
import { AppDownloads } from "@/components/app-downloads";
export const metadata: Metadata = { title: "Download the studio", alternates: { canonical: "/apps" } };
export default function AppsPage() {
  return <><SiteNav /><main id="main-content" className="apps-page shell">
    <p className="section-index">MAKE ROOM FOR YOUR NEXT IDEA</p>
    <h1>One idea.<br />Take it anywhere.</h1>
    <p className="page-intro">The app is free to download, and your original footage stays yours.</p>
    <AppDownloads />
    <section className="install-guide"><div><p className="section-index">FIRST THINGS FIRST</p><h2>From download<br />to your first cut.</h2></div><ol>
      <li><b>Install your studio</b><p>Open the Windows installer and follow the steps.</p></li>
      <li><b>Bring your footage</b><p>Choose a video file or paste a link, then sign in with your website account.</p></li>
      <li><b>Make it yours</b><p>Adjust the cut and text, then export. Keep your original video available to reopen saved drafts.</p></li>
    </ol></section>
  </main></>;
}
