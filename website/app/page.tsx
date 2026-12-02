import type { CSSProperties } from "react";
import AsciiBg from "@/components/ascii-bg";
import { CyberButton } from "@/components/ui/cyber-button";
import { StarOnGithub } from "@/components/ui/star-on-github";
import "./xp.css";

const features = [
  ["Import any source", "Paste a YouTube URL or drop in MP4, MOV, MKV, WebM or AVI (up to 2 GB)."],
  ["Word-level transcription", "faster-whisper transcribes with word timing and auto language detection."],
  ["Finds complete moments", "Scores context, clarity and payoff so clips stand alone."],
  ["Face-aware 9:16", "Reframes to vertical while keeping subjects in frame."],
  ["Editable captions", "Fix words, timing and style per clip."],
  ["Real editor", "Trim, split, text, audio, speed, crop, undo/redo."],
  ["Batch processing", "Queue the whole episode, watch stages progress."],
  ["Local & free", "Everything runs on your machine. No credits, no cloud."],
];

const heroCssVars = {
  "--primary": "#6d4aff",
  "--secondary": "#a78bfa",
  "--destructive": "#ef4444",
  "--foreground": "#e5e7eb",
  "--background": "#0b0b0d",
  "--border": "#374151",
  "--ring": "#6d4aff",
} as CSSProperties;

export default function Home() {
  return (
    <div
      style={{
        minHeight: "100vh",
        color: "#e5e7eb",
        background: "#0b0b0d",
        position: "relative",
        overflow: "hidden",
        ...heroCssVars,
      }}
    >
      <AsciiBg />
      <div style={{ position: "relative", zIndex: 1 }}>
        <header style={{ padding: "24px 40px", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div style={{ fontFamily: "monospace", fontWeight: 900, letterSpacing: "0.12em", fontSize: 28 }}>CLPZ</div>
          <div style={{ display: "flex", gap: 16, alignItems: "center" }}>
            <nav style={{ display: "flex", gap: 20, fontSize: 13, color: "#9ca3af" }}>
              <a href="#features">Features</a>
              <a href="#how">How it works</a>
              <a href="/download">Download</a>
            </nav>
            <StarOnGithub />
          </div>
        </header>

        <main style={{ maxWidth: 1100, margin: "0 auto", padding: "60px 24px" }}>
          <section style={{ textAlign: "center", marginBottom: 80 }}>
            <h1 style={{ fontSize: "clamp(40px,6vw,72px)", fontWeight: 900, lineHeight: 1.05, margin: 0 }}>
              Find the clip inside the video.
            </h1>
            <p style={{ fontSize: 20, color: "#9ca3af", maxWidth: 640, margin: "20px auto 0", fontWeight: 600 }}>
              CLPZ watches the whole recording, surfaces the moments that stand alone, and gives you the final cut.
              Free, local, no credits.
            </p>
            <div style={{ display: "flex", gap: 16, justifyContent: "center", marginTop: 32, flexWrap: "wrap" }}>
              <CyberButton asChild size="lg">
                <a href="https://github.com/dfhh40245-gif/clpz/releases/latest/download/CLPZ-Setup-Windows-x64.exe">Download for Windows</a>
              </CyberButton>
              <CyberButton variant="outline" size="lg">See how it works</CyberButton>
            </div>
          </section>

          <section id="features" style={{ marginBottom: 80 }}>
            <h2 style={{ fontSize: 32, fontWeight: 800, marginBottom: 24 }}>Features</h2>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(240px,1fr))", gap: 16 }}>
              {features.map(([t, d]) => (
                <div key={t} style={{ border: "1px solid #374151", padding: 20, background: "rgba(17,24,39,0.6)", backdropFilter: "blur(4px)" }}>
                  <div style={{ fontWeight: 700, marginBottom: 8 }}>{t}</div>
                  <div style={{ fontSize: 14, color: "#9ca3af" }}>{d}</div>
                </div>
              ))}
            </div>
          </section>

          <section id="how" style={{ marginBottom: 80 }}>
            <h2 style={{ fontSize: 32, fontWeight: 800, marginBottom: 24 }}>How it works</h2>
            <ol style={{ paddingLeft: 20, color: "#9ca3af", lineHeight: 1.8 }}>
              <li>Import a video or paste a YouTube URL.</li>
              <li>CLPZ transcribes and analyzes for complete moments.</li>
              <li>Review scored clips in the editor.</li>
              <li>Trim, caption, reframe, and export.</li>
            </ol>
          </section>

          <section style={{ textAlign: "center", marginBottom: 60 }}>
            <h2 style={{ fontSize: 32, fontWeight: 800, marginBottom: 16 }}>Ready to clip?</h2>
            <CyberButton asChild size="lg">
              <a href="https://github.com/dfhh40245-gif/clpz/releases/latest/download/CLPZ-Setup-Windows-x64.exe">Download the free app</a>
            </CyberButton>
          </section>
        </main>

        <footer style={{ padding: "24px 40px", color: "#6b7280", fontSize: 12, textAlign: "center" }}>
          © 2026 CLPZ — local, free, no paywalls.
        </footer>
      </div>
    </div>
  );
}
