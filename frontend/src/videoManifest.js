// Background b-roll for the welcome page. Files are served from Cloudflare R2
// (VITE_R2_VIDEO_BASE_URL) when that env var is set, falling back to the
// local videos/{desktop,mobile}/{light-mode,dark-mode}/ tree (via the
// frontend/public/videos symlink) for dev without R2 configured. Drop new
// clips into videos/ and add an entry here; upload to R2 separately.
//
// city/timezone drive the bottom-right city tab and bottom-left clock.

export const VIDEO_MANIFEST = {
  desktop: {
    light: [
      { file: "philly1.mp4", city: "Philadelphia", timezone: "America/New_York" },
      { file: "philly2.mp4", city: "Philadelphia", timezone: "America/New_York" },
      { file: "manhattan.mp4", city: "New York", timezone: "America/New_York" },
      { file: "minneapolis1.mp4", city: "Minneapolis", timezone: "America/Chicago" },
      { file: "london.mp4", city: "London", timezone: "Europe/London" },
      { file: "paris.mp4", city: "Paris", timezone: "Europe/Paris" },
      { file: "paris-et.mp4", city: "Paris", timezone: "Europe/Paris" },
      { file: "Vienna.mp4", city: "Vienna", timezone: "Europe/Vienna" },
      { file: "basilica-rome.mp4", city: "Rome", timezone: "Europe/Rome" },
      { file: "colosseum.mp4", city: "Rome", timezone: "Europe/Rome" },
      { file: "dubai-marina.mp4", city: "Dubai", timezone: "Asia/Dubai" },
      { file: "MBRL-dubai.mp4", city: "Dubai", timezone: "Asia/Dubai" },
    ],
    dark: [
      { file: "Seattle.mp4", city: "Seattle", timezone: "America/Los_Angeles" },
      { file: "Seoul.mp4", city: "Seoul", timezone: "Asia/Seoul" },
      { file: "burj-al-arab.mp4", city: "Dubai", timezone: "Asia/Dubai" },
      { file: "burj-khalifa.mp4", city: "Dubai", timezone: "Asia/Dubai" },
      { file: "donburi-osaka.mp4", city: "Osaka", timezone: "Asia/Tokyo" },
      { file: "hongkong.mp4", city: "Hong Kong", timezone: "Asia/Hong_Kong" },
      { file: "hongkong-victoria-bay.mp4", city: "Hong Kong", timezone: "Asia/Hong_Kong" },
      { file: "kuala-lumpur1.mp4", city: "Kuala Lumpur", timezone: "Asia/Kuala_Lumpur" },
      { file: "shanghai.mp4", city: "Shanghai", timezone: "Asia/Shanghai" },
      { file: "shibuya-crossing.mp4", city: "Tokyo", timezone: "Asia/Tokyo" },
      { file: "singapore.mp4", city: "Singapore", timezone: "Asia/Singapore" },
      { file: "singapore2.mp4", city: "Singapore", timezone: "Asia/Singapore" },
    ],
  },
  mobile: {
    // Vertical crops not shot yet — pickClip() falls back to the desktop
    // clips (letterboxed via object-fit: cover) until these are filled in.
    light: [],
    dark: [],
  },
};

export function pickClip(device, mode) {
  const bucket = VIDEO_MANIFEST[device]?.[mode];
  if (bucket && bucket.length > 0) {
    return { ...bucket[Math.floor(Math.random() * bucket.length)], device, mode };
  }
  // Fall back to the other mode on the same device (e.g. no dark clips yet),
  // then to the other device, before giving up entirely. The returned
  // device/mode always reflects where the clip actually came from, so
  // videoSrc() builds the right path.
  const otherMode = mode === "dark" ? "light" : "dark";
  const sameDeviceOther = VIDEO_MANIFEST[device]?.[otherMode];
  if (sameDeviceOther && sameDeviceOther.length > 0) {
    return { ...sameDeviceOther[Math.floor(Math.random() * sameDeviceOther.length)], device, mode: otherMode };
  }
  const otherDevice = device === "mobile" ? "desktop" : "mobile";
  const otherBucket = VIDEO_MANIFEST[otherDevice]?.[mode];
  if (otherBucket && otherBucket.length > 0) {
    return { ...otherBucket[Math.floor(Math.random() * otherBucket.length)], device: otherDevice, mode };
  }
  const otherDeviceOtherMode = VIDEO_MANIFEST[otherDevice]?.[otherMode];
  if (otherDeviceOtherMode && otherDeviceOtherMode.length > 0) {
    return { ...otherDeviceOtherMode[Math.floor(Math.random() * otherDeviceOtherMode.length)], device: otherDevice, mode: otherMode };
  }
  return null;
}

export function videoSrc(device, mode, file) {
  const modeDir = mode === "dark" ? "dark-mode" : "light-mode";
  const path = `${device}/${modeDir}/${file}`;
  const base = import.meta.env.VITE_R2_VIDEO_BASE_URL;
  if (base) {
    return `${base.replace(/\/$/, "")}/${path}`;
  }
  return `/videos/${path}`;
}
