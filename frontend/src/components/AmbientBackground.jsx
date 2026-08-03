import { useEffect, useRef } from "react";

/*
 * Canvas-rendered replacement for the old CSS `filter: blur()` + animated
 * `transform` ambient blobs. That combination triggers a Chromium/NVIDIA
 * compositor tile-invalidation bug that flickers on NVIDIA GPUs (confirmed
 * fine on iGPU/APU/AMD/Mac) — even after dropping the blur filter itself,
 * animating `transform` on large blended gradient layers still flickered on
 * the affected machine. Canvas 2D goes through a completely different
 * rasterization/compositing path (one bitmap, painted by us every frame)
 * so it sidesteps that layer-compositing bug entirely, at the cost of a
 * small amount of JS-driven paint work instead of "free" GPU compositing.
 *
 * Visual design (colors, sizes, positions, drift path, per-blob timing,
 * light/dark opacity) intentionally mirrors the previous `.blob-a/b/c/d` +
 * `blobDrift` CSS so the look is unchanged.
 */

// Blueprint/drafting palette — cyanotype blue with a faint graphite-brown
// and redline-adjacent warm accent, matching the v3.0 "Drafting Sheet"
// design system tokens in styles.css. Not used on the landing page.
const BLOBS_FULL = [
  { cx: 0.5, cxPx: -190, cy: 0, cyPx: 30, r: 310, from: "#5da9d6", mid: "#1b4f72", opacityLight: 0.16, opacityDark: 0.16, duration: 24000, delay: 0 },
  { cxAnchor: "right", cxPx: -150, cy: 0.28, cyPx: 0, r: 270, from: "#3d7ea6", mid: "#1b4f72", opacityLight: 0.14, opacityDark: 0.14, duration: 28000, delay: 5000 },
  { cx: 0.32, cxPx: 0, cyAnchor: "bottom", cyPx: -160, r: 240, from: "#8fc5e8", mid: "#5da9d6", opacityLight: 0.16, opacityDark: 0.14, duration: 20000, delay: 10000 },
  { cx: 0.14, cxPx: 0, cyAnchor: "bottom", cyPx: -80, r: 210, from: "#b5762a", mid: "#8b6a4a", opacityLight: 0.07, opacityDark: 0, duration: 26000, delay: 14000 },
];

const BLOBS_COMPACT = BLOBS_FULL.slice(0, 2);

const KEYFRAMES = [
  { t: 0, x: 0, y: 0, s: 1 },
  { t: 0.33, x: 26, y: -22, s: 1.06 },
  { t: 0.66, x: -16, y: 14, s: 0.95 },
  { t: 1, x: 0, y: 0, s: 1 },
];

function smoothstep(t) {
  return t * t * (3 - 2 * t);
}

function driftAt(progress) {
  for (let i = 0; i < KEYFRAMES.length - 1; i++) {
    const a = KEYFRAMES[i];
    const b = KEYFRAMES[i + 1];
    if (progress >= a.t && progress <= b.t) {
      const localT = smoothstep((progress - a.t) / (b.t - a.t));
      return {
        x: a.x + (b.x - a.x) * localT,
        y: a.y + (b.y - a.y) * localT,
        s: a.s + (b.s - a.s) * localT,
      };
    }
  }
  return { x: 0, y: 0, s: 1 };
}

export default function AmbientBackground({ variant = "full" }) {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    const blobs = variant === "compact" ? BLOBS_COMPACT : BLOBS_FULL;

    let width = 0;
    let height = 0;
    let dpr = Math.min(window.devicePixelRatio || 1, 2);

    const resize = () => {
      width = canvas.clientWidth;
      height = canvas.clientHeight;
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
    };
    resize();
    window.addEventListener("resize", resize);

    let isDark = document.documentElement.getAttribute("data-theme") === "dark";
    const themeObserver = new MutationObserver(() => {
      isDark = document.documentElement.getAttribute("data-theme") === "dark";
    });
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

    const start = performance.now();
    let rafId;

    const frame = (now) => {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      for (const blob of blobs) {
        const elapsed = ((now - start - blob.delay) % blob.duration + blob.duration) % blob.duration;
        const progress = elapsed / blob.duration;
        const { x: dx, y: dy, s } = driftAt(progress);

        const baseCx = blob.cxAnchor === "right" ? width + blob.cxPx : width * (blob.cx ?? 0) + blob.cxPx;
        const baseCy = blob.cyAnchor === "bottom" ? height + blob.cyPx : height * (blob.cy ?? 0) + blob.cyPx;
        const cx = baseCx + dx;
        const cy = baseCy + dy;
        const r = blob.r * s;

        const opacity = isDark ? blob.opacityDark : blob.opacityLight;
        if (opacity <= 0) continue;

        const gradient = ctx.createRadialGradient(cx, cy, 0, cx, cy, r);
        gradient.addColorStop(0, blob.from);
        gradient.addColorStop(0.35, blob.mid);
        gradient.addColorStop(0.7, "rgba(0,0,0,0)");

        ctx.globalAlpha = opacity;
        ctx.fillStyle = gradient;
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.fill();
      }

      rafId = requestAnimationFrame(frame);
    };
    rafId = requestAnimationFrame(frame);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", resize);
      themeObserver.disconnect();
    };
  }, [variant]);

  return (
    <div className="ambient-bg" aria-hidden="true">
      <canvas ref={canvasRef} className="ambient-canvas" />
      <div className="grid-overlay" />
    </div>
  );
}
