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
    const chars = "01";
    const cell = 6;

    const resize = () => {
      canvas.width = canvas.offsetWidth;
      canvas.height = canvas.offsetHeight;
    };
    resize();
    window.addEventListener("resize", resize);

    const draw = (t: number) => {
      const w = canvas.width;
      const h = canvas.height;
      ctx.fillStyle = "#02010A";
      ctx.fillRect(0, 0, w, h);

      const cols = Math.ceil(w / cell);
      const rows = Math.ceil(h / cell);
      ctx.font = `${cell + 1}px monospace`;
      ctx.textBaseline = "top";

      for (let y = 0; y < rows; y++) {
        for (let x = 0; x < cols; x++) {
          const nx = x / cols;
          const ny = y / rows;
          const v =
            Math.sin(nx * 6 + t * 0.001) * 0.5 +
            Math.cos(ny * 8 - t * 0.0012) * 0.5 +
            Math.sin((nx + ny) * 10 + t * 0.0008) * 0.3;
          const lum = (v + 1.3) / 2.6;
          if (lum < 0.35) continue;
          const ci = Math.floor(lum * chars.length) % chars.length;
          const ch = chars[ci];
          const g = Math.floor(100 + lum * 155);
          ctx.fillStyle = `rgba(0, ${g}, 102, ${0.35 + lum * 0.55})`;
          ctx.fillText(ch, x * cell, y * cell);
        }
      }

      // vignette
      const grad = ctx.createRadialGradient(w / 2, h / 2, Math.min(w, h) * 0.2, w / 2, h / 2, Math.max(w, h) * 0.7);
      grad.addColorStop(0, "rgba(0,0,0,0)");
      grad.addColorStop(1, "rgba(0,0,0,0.55)");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, w, h);

      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
    };
  }, []);

  return (
    <canvas
      ref={ref}
      className="absolute inset-0 w-full h-full"
      style={{ zIndex: 0 }}
    />
  );
}
