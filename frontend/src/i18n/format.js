// Arabic noun pluralization: MSA nouns take one of four forms depending on
// count — singular (1), dual (2), "few" plural (3-10), and "many" plural
// (11+, and also 0/fractions) — unlike English's simple singular/plural
// split. Getting this wrong (e.g. always using the "few" plural) reads as
// broken Arabic, not just informal, so each caller supplies all four forms.
function arabicForm(n, { one, two, few, many }) {
  const count = Math.abs(Math.round(n));
  if (count === 1) return one;
  if (count === 2) return two;
  if (count >= 3 && count <= 10) return few;
  return many;
}

export function formatMinutes(lang, n) {
  const count = Math.round(n);
  if (lang === "ar") {
    return arabicForm(count, {
      one: "دقيقة واحدة",
      two: "دقيقتان",
      few: `${count} دقائق`,
      many: `${count} دقيقة`,
    });
  }
  return `${count} min`;
}

export function formatHours(lang, n) {
  const count = Math.round(n);
  if (lang === "ar") {
    return arabicForm(count, {
      one: "ساعة واحدة",
      two: "ساعتان",
      few: `${count} ساعات`,
      many: `${count} ساعة`,
    });
  }
  return `${count}h`;
}

export function formatSourcesCount(lang, n) {
  const count = Math.round(n);
  if (lang === "ar") {
    return arabicForm(count, {
      one: "مصدر واحد",
      two: "مصدران",
      few: `${count} مصادر`,
      many: `${count} مصدرًا`,
    });
  }
  return `${count} source${count !== 1 ? "s" : ""}`;
}

// Mirrors the shape of App.jsx's original formatEtaDuration, but produces
// grammatically correct output in either language instead of always
// stitching an English "min"/"h" onto the number.
export function formatEtaDuration(lang, totalSeconds) {
  const safeSeconds = Math.max(0, Math.round(totalSeconds));
  const minutes = Math.ceil(safeSeconds / 60);
  if (minutes < 1) return lang === "ar" ? "أقل من دقيقة" : "< 1 min";
  if (minutes < 60) return lang === "ar" ? `~${formatMinutes(lang, minutes)}` : `~${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const remainingMinutes = minutes % 60;
  if (remainingMinutes === 0) return `~${formatHours(lang, hours)}`;
  return lang === "ar"
    ? `~${formatHours(lang, hours)} ${formatMinutes(lang, remainingMinutes)}`
    : `~${hours}h ${remainingMinutes}m`;
}

// Backend/job status codes are plain English enum values (e.g. "processing",
// "not_started"); this maps them to a display label per language rather than
// rendering the raw code to Arabic-reading users.
const STATUS_LABELS = {
  en: {
    idle: "idle",
    uploaded: "uploaded",
    processing: "processing",
    completed: "completed",
    failed: "failed",
    not_started: "not started",
    ingesting: "ingesting",
    ready: "ready",
  },
  ar: {
    idle: "خامل",
    uploaded: "تم الرفع",
    processing: "قيد المعالجة",
    completed: "مكتمل",
    failed: "فشل",
    not_started: "لم يبدأ",
    ingesting: "جارٍ الفهرسة",
    ready: "جاهز",
  },
};

export function statusLabel(lang, status) {
  const table = STATUS_LABELS[lang] || STATUS_LABELS.en;
  return table[status] || STATUS_LABELS.en[status] || status;
}
