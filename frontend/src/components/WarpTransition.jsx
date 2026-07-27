import { useEffect, useRef } from "react";

/*
 * Full-screen "flying through a tunnel" transition played once when the
 * user clicks Start a Scan, covering the swap from the welcome page to
 * login/dashboard. Rendered on <canvas> (not CSS transform/filter) for the
 * same reason as AmbientBackground: an animated blended-gradient layer on
 * NVIDIA/Chrome flickers, and a one-off transition is exactly the kind of
 * thing you don't want stuttering.
 */

export const WARP_DURATION_MS = 900;
const STREAK_COUNT = 180;
const FADE_IN_END = 0.06;
const FADE_OUT_START = 0.82;

// easeInExpo — near-flat start, violent acceleration toward the end. Gives
// the "camera punching through" feel instead of a uniform crawl-to-speed.
function easeInExpo(x) {
  return x <= 0 ? 0 : Math.pow(2, 10 * x - 10);
}

function smoothstep(edge0, edge1, x) {
  const t = Math.min(1, Math.max(0, (x - edge0) / (edge1 - edge0)));
  return t * t * (3 - 2 * t);
}

export default function WarpTransition({ active, onMidpoint }) {
  const canvasRef = useRef(null);
  const overlayRef = useRef(null);
  const onMidpointRef = useRef(onMidpoint);
  useEffect(() => { onMidpointRef.current = onMidpoint; }, [onMidpoint]);

  useEffect(() => {
    if (!active) return;
    const canvas = canvasRef.current;
    const overlay = overlayRef.current;
    const ctx = canvas.getContext("2d");
    let dpr = Math.min(window.devicePixelRatio || 1, 2);
    let width = 0;
    let height = 0;

    const resize = () => {
      width = canvas.clientWidth;
      height = canvas.clientHeight;
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
    };
    resize();
    window.addEventListener("resize", resize);

    // Each streak spawns at a staggered offset instead of all launching
    // from the center simultaneously (which read as a static "spoke" burst
    // rather than continuous motion), and carries its own size/color/speed
    // variance so the field doesn't look uniform.
    const streaks = Array.from({ length: STREAK_COUNT }, () => ({
      angle: Math.random() * Math.PI * 2,
      spawn: Math.random() * 0.4,
      reach: 0.75 + Math.random() * 0.55,
      widthMix: Math.random(),
      hueMix: Math.random(),
      prevP: 0,
    }));

    const start = performance.now();
    let rafId;
    let firedMidpoint = false;
    const maxRadius = Math.hypot(width, height) * 0.62;

    const frame = (now) => {
      const t = Math.min((now - start) / WARP_DURATION_MS, 1);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      const envelope =
        smoothstep(0, FADE_IN_END, t) * (1 - smoothstep(FADE_OUT_START, 1, t));
      if (overlay) overlay.style.opacity = String(envelope);

      // Trailing fade (not a full clear) leaves short motion-blur streaks
      // behind each line — what sells the "speed" of the tunnel.
      ctx.fillStyle = `rgba(6, 4, 18, ${0.34 + 0.3 * t})`;
      ctx.fillRect(0, 0, width, height);

      const cx = width / 2;
      const cy = height / 2;

      // Warm core glow that blooms as the tunnel accelerates — doubles as
      // cover for the page swap at the midpoint, and reads as "flying
      // toward a light" rather than just flying into a dark void.
      const glowStrength = smoothstep(0.25, 0.75, t) * (1 - smoothstep(0.9, 1, t));
      if (glowStrength > 0.01) {
        const glowRadius = Math.max(width, height) * (0.15 + 0.5 * glowStrength);
        const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, glowRadius);
        glow.addColorStop(0, `rgba(255, 255, 255, ${0.55 * glowStrength})`);
        glow.addColorStop(0.35, `rgba(196, 181, 253, ${0.28 * glowStrength})`);
        glow.addColorStop(1, "rgba(196, 181, 253, 0)");
        ctx.fillStyle = glow;
        ctx.fillRect(0, 0, width, height);
      }

      for (const s of streaks) {
        const localT = Math.min(1, Math.max(0, (t - s.spawn) / (1 - s.spawn)));
        const eased = easeInExpo(localT);
        const p = eased * s.reach;
        const radius = p * maxRadius;
        const prevRadius = s.prevP * maxRadius;
        s.prevP = p;

        if (radius <= prevRadius) continue;

        const x1 = cx + Math.cos(s.angle) * prevRadius;
        const y1 = cy + Math.sin(s.angle) * prevRadius;
        const x2 = cx + Math.cos(s.angle) * radius;
        const y2 = cy + Math.sin(s.angle) * radius;

        // Color drifts from cool indigo (far/slow) to warm white (close/
        // fast), with a per-streak hue tilt toward violet or pink so the
        // field has some chromatic variety instead of one flat tint.
        const heat = Math.min(1, localT * 1.15);
        const r = Math.round(120 + s.hueMix * 60 + heat * 135);
        const g = Math.round(100 + s.hueMix * 40 + heat * 155);
        const b = Math.round(230 - s.hueMix * 30 + heat * 25);

        const alpha = (0.25 + 0.6 * heat) * envelope;
        ctx.strokeStyle = `rgba(${Math.min(255, r)}, ${Math.min(255, g)}, ${Math.min(255, b)}, ${alpha})`;
        ctx.lineWidth = (0.8 + s.widthMix * 1.4) * (0.5 + heat * 2.2);
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.stroke();
      }

      if (t >= 0.5 && !firedMidpoint) {
        firedMidpoint = true;
        onMidpointRef.current?.();
      }

      if (t < 1) {
        rafId = requestAnimationFrame(frame);
      }
    };
    rafId = requestAnimationFrame(frame);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", resize);
    };
  }, [active]);

  if (!active) return null;

  return (
    <div ref={overlayRef} className="warp-overlay" aria-hidden="true" style={{ opacity: 0 }}>
      <canvas ref={canvasRef} className="warp-canvas" />
    </div>
  );
}
