"use client";

import { useCallback, useRef, useState } from "react";

type Win = {
  id: string;
  title: string;
  x: number;
  y: number;
  w: number;
  h: number;
  z: number;
  open: boolean;
};

const INITIAL: Win[] = [
  { id: "intro", title: "CLPZ.exe - Welcome", x: 40, y: 30, w: 420, h: 260, z: 1, open: true },
  { id: "import", title: "Import Video", x: 480, y: 60, w: 360, h: 250, z: 2, open: true },
  { id: "transcribe", title: "Transcript", x: 90, y: 320, w: 400, h: 280, z: 3, open: true },
  { id: "clips", title: "Clip Finder", x: 520, y: 330, w: 400, h: 300, z: 4, open: true },
];

export default function XpShowcase() {
  const [wins, setWins] = useState<Win[]>(INITIAL);
  const [topZ, setTopZ] = useState(5);
  const drag = useRef<{ id: string; ox: number; oy: number } | null>(null);

  const bringToFront = (id: string) => {
    setTopZ((z) => z + 1);
    setWins((ws) => ws.map((w) => (w.id === id ? { ...w, z: topZ + 1 } : w)));
  };

  const close = (id: string) => setWins((ws) => ws.map((w) => (w.id === id ? { ...w, open: false } : w)));
  const reopen = (id: string) => {
    setTopZ((z) => z + 1);
    setWins((ws) => ws.map((w) => (w.id === id ? { ...w, open: true, z: topZ + 1 } : w)));
  };

  const onDown = (id: string, e: React.MouseEvent) => {
    const w = wins.find((x) => x.id === id)!;
    drag.current = { id, ox: e.clientX - w.x, oy: e.clientY - w.y };
    bringToFront(id);
    const move = (ev: MouseEvent) => {
      if (!drag.current) return;
      const { id, ox, oy } = drag.current;
      setWins((ws) => ws.map((x) => (x.id === id ? { ...x, x: ev.clientX - ox, y: ev.clientY - oy } : x)));
    };
    const up = () => {
      drag.current = null;
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };

  const [typed, setTyped] = useState("");
  const fullText = "This changed everything. Keep watching to the end.";
  const [score, setScore] = useState(87);
  const [clips, setClips] = useState([
    { t: "The moment it clicked", s: 92 },
    { t: "Don't skip this part", s: 88 },
    { t: "Final punchline", s: 81 },
  ]);

  const typeNext = useCallback(() => {
    setTyped((prev) => (prev.length < fullText.length ? fullText.slice(0, prev.length + 1) : ""));
  }, []);

  return (
    <div className="xp-desktop">
      <div className="xp-sky" />
      <div className="xp-hill" />
      <div className="xp-clouds">
        <span className="cloud c1" />
        <span className="cloud c2" />
        <span className="cloud c3" />
      </div>

      <div className="xp-icons">
        <button className="xp-icon" onClick={() => reopen("import")}>
          <span>📼</span>Import
        </button>
        <button className="xp-icon" onClick={() => reopen("transcribe")}>
          <span>📝</span>Transcript
        </button>
        <button className="xp-icon" onClick={() => reopen("clips")}>
          <span>✂️</span>Clip Finder
        </button>
        <button className="xp-icon" onClick={() => reopen("intro")}>
          <span>🎬</span>CLPZ
        </button>
      </div>

      {wins.map((w) =>
        w.open ? (
          <div
            key={w.id}
            className="xp-window"
            style={{ left: w.x, top: w.y, width: w.w, height: w.h, zIndex: w.z }}
          >
            <div className="xp-titlebar" onMouseDown={(e) => onDown(w.id, e)}>
              <span className="xp-title">{w.title}</span>
              <div className="xp-buttons">
                <button onClick={() => close(w.id)}>×</button>
              </div>
            </div>
            <div className="xp-body">
              {w.id === "intro" && (
                <div>
                  <h3>Find the clip inside the video.</h3>
                  <p>Local, free, no credits. Drop a video or paste a YouTube link.</p>
                  <ul>
                    <li>Word-by-word transcription</li>
                    <li>Face-aware 9:16 reframing</li>
                    <li>Captioned, editable clips</li>
                    <li>Export to your Videos folder</li>
                  </ul>
                </div>
              )}
              {w.id === "import" && (
                <div>
                  <div className="xp-dropzone">Drop video here or paste URL</div>
                  <p className="xp-small">Supports MP4, MOV, MKV, WebM, AVI · up to 2 GB</p>
                  <div className="xp-row">
                    <button className="xp-btn" onClick={() => reopen("transcribe")}>Create clips</button>
                  </div>
                </div>
              )}
              {w.id === "transcribe" && (
                <div>
                  <div className="xp-transcript">
                    <span className="xp-cursor">{typed}</span>
                  </div>
                  <button className="xp-btn" onClick={typeNext}>Type next</button>
                  <p className="xp-small">Auto-detected language · faster-whisper</p>
                </div>
              )}
              {w.id === "clips" && (
                <div>
                  <div className="xp-score">
                    <span>Top clip score</span>
                    <strong>{score}</strong>
                  </div>
                  <button className="xp-btn" onClick={() => setScore(Math.max(60, score - 3 + Math.round(Math.random() * 6)))}>
                    Rescore
                  </button>
                  <ul className="xp-clips">
                    {clips.map((c, i) => (
                      <li key={i}>
                        <span>{c.t}</span>
                        <b>{c.s}</b>
                      </li>
                    ))}
                  </ul>
                  <button
                    className="xp-btn"
                    onClick={() =>
                      setClips((cs) => [
                        ...cs,
                        { t: `New moment ${cs.length + 1}`, s: 70 + Math.round(Math.random() * 25) },
                      ])
                    }
                  >
                    + Add clip
                  </button>
                </div>
              )}
            </div>
          </div>
        ) : null
      )}

      <div className="xp-taskbar">
        <button className="xp-start" onClick={() => wins.forEach((w) => reopen(w.id))}>Start</button>
        <div className="xp-tasks">
          {wins
            .filter((w) => w.open)
            .map((w) => (
              <button key={w.id} className="xp-task" onClick={() => bringToFront(w.id)}>
                {w.title}
              </button>
            ))}
        </div>
        <div className="xp-clock">{new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</div>
      </div>
    </div>
  );
}
