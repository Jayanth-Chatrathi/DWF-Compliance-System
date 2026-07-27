import { useEffect, useMemo, useState } from "react";
import AmbientBackground from "./AmbientBackground";
import { pickClip, videoSrc } from "../videoManifest";

const MOBILE_BREAKPOINT = 768;

function useIsMobile() {
  const [isMobile, setIsMobile] = useState(
    typeof window !== "undefined" && window.innerWidth <= MOBILE_BREAKPOINT
  );
  useEffect(() => {
    const onResize = () => setIsMobile(window.innerWidth <= MOBILE_BREAKPOINT);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return isMobile;
}

function usePrefersReducedMotion() {
  const [reduced, setReduced] = useState(
    typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
  );
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => setReduced(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  return reduced;
}

function ClockTag({ timezone }) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);

  const time = useMemo(() => {
    try {
      return new Intl.DateTimeFormat("en-US", {
        timeZone: timezone,
        hour: "numeric",
        minute: "2-digit",
        hour12: true,
      }).format(now);
    } catch {
      return null;
    }
  }, [now, timezone]);

  const zoneAbbr = useMemo(() => {
    try {
      const parts = new Intl.DateTimeFormat("en-US", {
        timeZone: timezone,
        timeZoneName: "short",
      }).formatToParts(now);
      return parts.find((p) => p.type === "timeZoneName")?.value ?? "";
    } catch {
      return "";
    }
  }, [now, timezone]);

  if (!time) return null;
  return (
    <div className="video-bg-tag video-bg-tag-time" aria-hidden="true">
      {time} <span className="video-bg-tag-muted">{zoneAbbr}</span>
    </div>
  );
}

/*
 * Welcome-page background: b-roll of the city the clip was shot in, swapped
 * for day/night footage alongside the light/dark theme, and a separate
 * vertical crop set for phones. Clips are dropped into
 * videos/{desktop,mobile}/{light-mode,dark-mode}/ (served via the
 * frontend/public/videos symlink) and registered in videoManifest.js.
 *
 * Falls back to <AmbientBackground> (the blob canvas) when no clip exists
 * yet for the current device/theme combination, or when the user has asked
 * for reduced motion.
 */
export default function VideoBackground({ theme }) {
  const isMobile = useIsMobile();
  const reducedMotion = usePrefersReducedMotion();
  const device = isMobile ? "mobile" : "desktop";
  const mode = theme === "light" ? "light" : "dark";

  const clip = useMemo(() => {
    if (reducedMotion) return null;
    return pickClip(device, mode);
  }, [device, mode, reducedMotion]);

  if (!clip) {
    return <AmbientBackground variant="full" />;
  }

  const src = videoSrc(clip.device, clip.mode, clip.file);

  return (
    <div className="video-bg" aria-hidden="true">
      <video
        key={src}
        className="video-bg-video"
        src={src}
        autoPlay
        loop
        muted
        playsInline
      />
      {clip.timezone && <ClockTag timezone={clip.timezone} />}
      {clip.city && (
        <div className="video-bg-tag video-bg-tag-city">{clip.city}</div>
      )}
    </div>
  );
}
