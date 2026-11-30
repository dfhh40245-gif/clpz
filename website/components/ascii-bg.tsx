"use client";

import { useEffect, useRef } from "react";

export default function AsciiBg() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let raf = 0;
    const cell = 4;
    const colors = ["#02010A", "#04052E", "#3D2C8D", "#916BBF"];

    const resize = () => {
      const s = 0.5;
      canvas.width = Math.max(1, Math.floor(canvas.offsetWidth * s));
      canvas.height = Math.max(1, Math.floor(canvas.offsetHeight * s));
      canvas.style.width = "100%";
      canvas.style.height = "100%";
    };
    resize();
    window.addEventListener("resize", resize);

    // offscreen source for sampling
    const src = document.createElement("canvas");
    const sctx = src.getContext("2d")!;

    let frame = 0;
    const draw = (t: number) => {
      frame++;
      if (frame % 2 !== 0) { raf = requestAnimationFrame(draw); return; }
      const w = canvas.width;
      const h = canvas.height;
      src.width = w;
      src.height = h;

      // procedural silk background
      const grad = sctx.createLinearGradient(0, 0, w, h);
      grad.addColorStop(0, colors[0]);
      grad.addColorStop(0.33, colors[1]);
      grad.addColorStop(0.66, colors[2]);
      grad.addColorStop(1, colors[3]);
      sctx.fillStyle = grad;
      sctx.fillRect(0, 0, w, h);

      // animated waves
      sctx.globalCompositeOperation = "lighter";
      for (let i = 0; i < 3; i++) {
        const g = sctx.createRadialGradient(
          w * (0.3 + 0.4 * Math.sin(t * 0.0003 + i)),
          h * (0.4 + 0.3 * Math.cos(t * 0.0004 + i)),
          0,
          w * (0.3 + 0.4 * Math.sin(t * 0.0003 + i)),
          h * (0.4 + 0.3 * Math.cos(t * 0.0004 + i)),
          Math.max(w, h) * 0.6
        );
        g.addColorStop(0, `rgba(145,107,191,${0.18 + i * 0.05})`);
        g.addColorStop(1, "rgba(0,0,0,0)");
        sctx.fillStyle = g;
        sctx.fillRect(0, 0, w, h);
      }
      sctx.globalCompositeOperation = "source-over";

      // grain
      const img = sctx.getImageData(0, 0, w, h);
      const data = img.data;
      for (let i = 0; i < data.length; i += 4) {
        const n = (Math.random() - 0.5) * 24;
        data[i] = Math.min(255, Math.max(0, data[i] + n));
        data[i + 1] = Math.min(255, Math.max(0, data[i + 1] + n));
        data[i + 2] = Math.min(255, Math.max(0, data[i + 2] + n));
      }
      sctx.putImageData(img, 0, 0);

      // clear main
      ctx.fillStyle = colors[0];
      ctx.fillRect(0, 0, w, h);

      const cols = Math.ceil(w / cell);
      const rows = Math.ceil(h / cell);
      const srcData = sctx.getImageData(0, 0, w, h).data;

      for (let y = 0; y < rows; y++) {
        for (let x = 0; x < cols; x++) {
          const px = x * cell;
          const py = y * cell;
          // sample center
          const idx = (py * w + px) * 4;
          const r = srcData[idx];
          const g = srcData[idx + 1];
          const b = srcData[idx + 2];
          const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
          // contrast 1.15
          const cLum = Math.min(1, Math.max(0, (lum - 0.5) * 1.15 + 0.5));
          if (cLum < 0.15) continue;
          // coverage 100%, density 0, edgeEmphasis 40 -> skip some low
          if (Math.random() < (1 - 1) * 0) {
            // no-op
          }
          // flicker
          if (Math.random() < 0.02) continue;

          const size = Math.max(1, cell * (0.4 + cLum * 0.9));
          const off = (cell - size) / 2;
          // tint #00ff66 overlay at 45%: mix source with tint
          const tr = 0, tg = 255, tb = 102;
          const alpha = 0.35 + cLum * 0.55;
          const fr = Math.round(r * (1 - 0.45) + tr * 0.45);
          const fg = Math.round(g * (1 - 0.45) + tg * 0.45);
          const fb = Math.round(b * (1 - 0.45) + tb * 0.45);
          ctx.fillStyle = `rgba(${fr},${fg},${fb},${alpha})`;
          ctx.fillRect(px + off, py + off, size, size);
        }
      }

      // scanlines
      ctx.fillStyle = "rgba(0,0,0,0.18)";
      for (let y = 0; y < h; y += 3) {
        ctx.fillRect(0, y, w, 1);
      }

      // vignette
      const vg = ctx.createRadialGradient(w / 2, h / 2, Math.min(w, h) * 0.25, w / 2, h / 2, Math.max(w, h) * 0.75);
      vg.addColorStop(0, "rgba(0,0,0,0)");
      vg.addColorStop(1, "rgba(0,0,0,0.6)");
      ctx.fillStyle = vg;
      ctx.fillRect(0, 0, w, h);

      // chromatic hint: slight rgb offset not full, skip for perf

      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
    };
  }, []);

  return <canvas ref={ref} style={{ position: "absolute", inset: 0, width: "100%", height: "100%", zIndex: 0 }} />;
}
