import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import { Brand } from "@/components/brand";
import { ThemeToggle } from "@/components/theme-toggle";
import { SmokeyBackground } from "@/components/smokey-background";
import { AuthForm } from "./auth-form";

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ error?: string; desktop_link?: string }> }) {
  const params = await searchParams;
  const desktopLink = typeof params.desktop_link === "string" && /^[A-Za-z0-9_-]{32,128}$/.test(params.desktop_link)
    ? params.desktop_link : "";
  let signedIn = false;
  try {
    const supabase = await createClient();
    const { data } = await supabase.auth.getUser();
    signedIn = !!data.user;
  } catch { /* The form explains missing configuration if clicked. */ }
  if (signedIn) redirect(desktopLink ? `/account?desktop_link=${encodeURIComponent(desktopLink)}` : "/account");

  return <main className="auth-page"><SmokeyBackground /><nav className="nav shell auth-nav"><Brand /><ThemeToggle /></nav><AuthForm authError={params.error === "oauth"} next={desktopLink ? `/account?desktop_link=${encodeURIComponent(desktopLink)}` : "/account"} /></main>;
}
