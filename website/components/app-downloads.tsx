import { WindowsMark } from "./platform-marks";

export function AppDownloads() {
  return <div className="platform-grid">
    <article className="platform-card">
      <div className="platform-top"><WindowsMark /><span className="release-tag">Desktop studio</span></div>
      <h3>A little more room.<br />A lot more control.</h3>
      <p>Find moments in long recordings, refine captions, and finish your clips on Windows.</p>
      <ul><li>Transcription & captions included</li><li>Timeline, text, audio & speed tools</li><li>Original footage stays untouched</li></ul>
      <a href="/download" className="download-action">Download for Windows <span aria-hidden="true">↓</span></a>
      <small>Windows 10 / 11 · 64-bit installer</small>
    </article>
  </div>;
}
