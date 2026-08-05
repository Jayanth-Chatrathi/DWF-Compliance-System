import { useEffect, useRef, useState } from "react";
import api from "./apiClient";
import { useLanguage } from "./i18n/LanguageContext";
import { formatEtaDuration, formatSourcesCount, statusLabel } from "./i18n/format";
import EntitySummary from "./components/EntitySummary";
import DownloadableFiles from "./components/DownloadableFiles";
import FloorExplorer from "./components/FloorExplorer";
import FileUpload from "./components/FileUpload";
import ScanList from "./components/ScanList";
import ScanDetail from "./components/ScanDetail";
import ChatJobList from "./components/ChatJobList";
import LiveEventLog from "./components/LiveEventLog";
import { supabase } from "./supabaseClient";
import AuthForm from "./components/AuthForm";
import ResetPasswordForm from "./components/ResetPasswordForm";
import ProcessingStatus from "./components/ProcessingStatus";
import AmbientBackground from "./components/AmbientBackground";
import VideoBackground from "./components/VideoBackground";
import WarpTransition, { WARP_DURATION_MS } from "./components/WarpTransition";

const FAQ_DOCS_URL = import.meta.env.VITE_FAQ_DOCS_URL || "http://localhost:8000/faq";

const PAGES = {
  HOME: "home",
  DOCS: "documents",
  CHAT: "chat",
  PROFILE: "profile",
};

const GREETINGS = [
  "Welcome","Willkommen","Marhaba","Bienvenido","Bonjour","Benvenuto",
  "Namaste","Shalom","Konnichiwa","Yōkoso","ようこそ",
  "Ni Hao","欢迎","Ola","Sawatdee","Privet","Merhaba","Ahlan",
  "Karibu","Dobro dosli",
];

const MENU_ITEMS = [
  { key: PAGES.HOME, labelKey: "common.dashboard", short: "H" },
  { key: PAGES.DOCS, labelKey: "common.documents", short: "D" },
  { key: PAGES.CHAT, labelKey: "common.chat",      short: "C" },
];

/* ── SVG Icon Components ── */
function IconHome()     { return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/></svg>; }
function IconFiles()    { return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>; }
function IconChat()     { return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>; }
function IconUser()     { return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>; }
function IconMoon()     { return <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>; }
function IconSun()      { return <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="4"/><line x1="12" y1="2" x2="12" y2="6"/><line x1="12" y1="18" x2="12" y2="22"/><line x1="4.93" y1="4.93" x2="7.76" y2="7.76"/><line x1="16.24" y1="16.24" x2="19.07" y2="19.07"/><line x1="2" y1="12" x2="6" y2="12"/><line x1="18" y1="12" x2="22" y2="12"/><line x1="4.93" y1="19.07" x2="7.76" y2="16.24"/><line x1="16.24" y1="7.76" x2="19.07" y2="4.93"/></svg>; }
function IconChevronLeft()  { return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><polyline points="15 18 9 12 15 6"/></svg>; }
function IconChevronRight() { return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><polyline points="9 18 15 12 9 6"/></svg>; }
function IconMenu() { return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>; }
function IconX()    { return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>; }

const NAV_ICONS = {
  [PAGES.HOME]:    <IconHome />,
  [PAGES.DOCS]:    <IconFiles />,
  [PAGES.CHAT]:    <IconChat />,
  [PAGES.PROFILE]: <IconUser />,
};

// Maps a status/ready-state word to a title-block field's accent class
// (ok/warn/error/active) so the "STATUS" field in each sheet's header
// reads at a glance, the way a drawing's revision stamp does.
function titleBlockStatusClass(status) {
  if (status === "completed" || status === "ready") return "tb-ok";
  if (status === "failed") return "tb-error";
  if (status === "processing" || status === "ingesting" || status === "uploaded") return "tb-active";
  return "";
}

// The landing page's greeting used to read a name typed once into a Profile
// "Display Name" field and cached in localStorage forever - it never cleared on
// sign-out, so a signed-out visitor on a shared machine would still see the last
// signed-in user's name. Deriving it fresh from the current session instead means
// it's always tied to who's actually logged in right now (falls back to the
// generic "user" placeholder once session is null, i.e. right after sign-out).
function deriveFirstNameFromSession(session, fallback) {
  const user = session?.user;
  if (!user) return fallback;
  const meta = user.user_metadata || {};
  const metaName = String(meta.full_name || meta.name || meta.first_name || "").trim();
  if (metaName) return metaName.split(/\s+/)[0];
  const localPart = String(user.email || "").split("@")[0] || "";
  const first = localPart.split(/[._-]+/)[0] || localPart;
  return first ? first.charAt(0).toUpperCase() + first.slice(1) : fallback;
}

// Same idea as a browser/download-manager's "time remaining": track
// (timestamp, progress%) samples since the job started and extrapolate from
// the observed rate, rather than the old approach of parsing specific
// internal pipeline event names (fragile - see estimateEta git history: it
// depended entirely on per-page "Relationship benchmark statistics" events
// that the full pipeline stopped emitting once whole-drawing relationship
// detection was moved out of the per-page pass, so it was permanently stuck
// on "Calculating...").
function estimateEta(statusData, progressSamples, lang, t) {
  if (statusData?.status !== "processing") return null;

  const progress = statusData?.progress ?? 0;
  const samples = Array.isArray(progressSamples) ? progressSamples : [];

  if (progress <= 0 || samples.length < 2) {
    return { text: t("eta.calculating"), seconds: null, confidence: { score: 0.15, label: t("eta.confidenceLow"), sampleCount: samples.length } };
  }
  if (progress >= 100) {
    return { text: t("eta.almostDone"), seconds: 0, confidence: { score: 1, label: t("eta.confidenceHigh"), sampleCount: samples.length } };
  }

  const first = samples[0];
  const last = samples[samples.length - 1];
  const totalElapsedSeconds = Math.max(0.001, (last.t - first.t) / 1000);
  const overallRate = (last.p - first.p) / totalElapsedSeconds; // % per second

  // Weight the recent window more heavily than the whole-job average (like
  // a download manager re-estimating from recent throughput) so the ETA
  // reacts if the pipeline speeds up or slows down partway through.
  const windowMs = 20000;
  const windowStart = [...samples].reverse().find((s) => last.t - s.t >= windowMs) || first;
  const windowElapsedSeconds = Math.max(0.001, (last.t - windowStart.t) / 1000);
  const windowRate = (last.p - windowStart.p) / windowElapsedSeconds;

  const effectiveRate = windowRate > 0 ? windowRate : overallRate;
  if (effectiveRate <= 0) {
    return { text: t("eta.calculating"), seconds: null, confidence: { score: 0.2, label: t("eta.confidenceLow"), sampleCount: samples.length } };
  }

  const remainingSeconds = (100 - progress) / effectiveRate;
  const etaAt = new Date(Date.now() + remainingSeconds * 1000);
  const etaClock = etaAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  const rateDelta = Math.abs(windowRate - overallRate) / Math.max(overallRate, 0.001);
  let confidenceScore = 0.4;
  if (samples.length >= 6)      confidenceScore = 0.75;
  else if (samples.length >= 3) confidenceScore = 0.55;
  if (rateDelta > 0.6) confidenceScore = Math.max(0.3, confidenceScore - 0.2);

  const confidenceLabel = confidenceScore >= 0.75 ? t("eta.confidenceHigh") : confidenceScore >= 0.55 ? t("eta.confidenceMedium") : t("eta.confidenceLow");

  return {
    text: `${formatEtaDuration(lang, remainingSeconds)} ${t("eta.etaSuffix", { clock: etaClock })}`,
    seconds: remainingSeconds,
    confidence: { score: confidenceScore, label: confidenceLabel, sampleCount: samples.length },
  };
}

// Isolated so its 0.5s blink tick only re-renders this one span, not the
// whole App tree (which used to happen when the interval lived in App's own
// state - visibly sluggish on heavier pages like the video background/chat).
function BlinkingCaret() {
  const [visible, setVisible] = useState(true);
  useEffect(() => {
    const blink = window.setInterval(() => setVisible((v) => !v), 500);
    return () => window.clearInterval(blink);
  }, []);
  return (
    <span className="welcome-caret" style={{ opacity: visible ? 1 : 0 }}>|</span>
  );
}

function App() {
  const { lang, toggleLang, t } = useLanguage();
  const [activePage, setActivePage]         = useState(PAGES.HOME);
  const [showBootLanding, setShowBootLanding] = useState(true);
  const [docsTab, setDocsTab]               = useState("scans");
  const [selectedScanId, setSelectedScanId] = useState(null);
  const [theme, setTheme]                   = useState("dark");
  const [welcomeText, setWelcomeText]       = useState(`${GREETINGS[0]} ${t("common.user")}`);
  const [selectedFile, setSelectedFile]     = useState(null);
  const [jobId, setJobId]                   = useState("");
  const [statusData, setStatusData]         = useState({ status: "idle", progress: 0, stage: "Uploading", errors: [] });
  const [results, setResults]               = useState(null);
  const [events, setEvents]                 = useState([]);
  const [busy, setBusy]                     = useState(false);
  const [message, setMessage]               = useState("");
  const [emailOnComplete, setEmailOnComplete] = useState(false);
  const [autoOpenEmailModal, setAutoOpenEmailModal] = useState(false);
  const [session, setSession]               = useState(null);
  const firstName                           = deriveFirstNameFromSession(session, t("common.user"));
  const [isRecovery, setIsRecovery]         = useState(false);
  const [authLoading, setAuthLoading]       = useState(true);
  const [authIntent, setAuthIntent]         = useState(false);
  const [warping, setWarping]               = useState(false);

  const [menuOpen, setMenuOpen]             = useState(false);
  const [ragStatus, setRagStatus]           = useState({ status: "not_started", chunk_count: 0 });
  const [chatHistory, setChatHistory]       = useState([]);
  const [chatInput, setChatInput]           = useState("");
  const [chatLoading, setChatLoading]       = useState(false);
  const [expandedSources, setExpandedSources] = useState(new Set());

  const pollRef             = useRef(null);
  const lastEventSeqRef     = useRef(0);
  const pollInFlightRef     = useRef(false);
  const ragPollRef          = useRef(null);
  const chatBottomRef       = useRef(null);
  const progressSamplesRef  = useRef([]);

  useEffect(() => () => {
    if (pollRef.current)    clearInterval(pollRef.current);
    if (ragPollRef.current) clearInterval(ragPollRef.current);
  }, []);

  useEffect(() => {
    supabase.auth.getSession().then(({ data: { session } }) => {
      setSession(session);
      setAuthLoading(false);
    });

    const { data: { subscription } } = supabase.auth.onAuthStateChange((event, session) => {
      setSession(session);
      if (event === "PASSWORD_RECOVERY") {
        setIsRecovery(true);
      }
    });

    return () => subscription.unsubscribe();
  }, []);

  useEffect(() => {
    chatBottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chatHistory, chatLoading]);

  useEffect(() => { setMenuOpen(false); }, [activePage]);

  // Coming from the welcome page's "Start a Scan" button while signed out:
  // once sign-in/sign-up completes, continue straight to the dashboard
  // instead of leaving the user stuck on the auth form.
  useEffect(() => {
    if (session && authIntent) {
      setAuthIntent(false);
      setShowBootLanding(false);
      setActivePage(PAGES.HOME);
    }
  }, [session, authIntent]);

  // Polls regardless of which tab is active (not just PAGES.CHAT) so the
  // "ready" nav badge can appear while the user is still on the dashboard,
  // before they've ever opened the Chat tab.
  useEffect(() => {
    if (!jobId) {
      if (ragPollRef.current) { clearInterval(ragPollRef.current); ragPollRef.current = null; }
      return;
    }
    const poll = async () => {
      try {
        const data = await api.get(`/rag/status/${jobId}`);
        setRagStatus(data.data);
        if (data.data.status === "ready" || data.data.status === "failed") {
          clearInterval(ragPollRef.current); ragPollRef.current = null;
        }
      } catch (_) {}
    };
    poll();
    ragPollRef.current = setInterval(poll, 1500);
    return () => { if (ragPollRef.current) { clearInterval(ragPollRef.current); ragPollRef.current = null; } };
  }, [jobId]);

  // Rehydrate any persisted chat turns for this job (see api/db.py chat_messages)
  // so reopening the Chat tab doesn't start from an empty conversation.
  useEffect(() => {
    if (!jobId || activePage !== PAGES.CHAT) return;
    let cancelled = false;
    api
      .get(`/chat/${jobId}/history`)
      .then(({ data }) => {
        if (cancelled) return;
        const messages = data?.messages || [];
        if (messages.length > 0) {
          setChatHistory(messages.map((m) => ({ role: m.role, content: m.content, sources: [] })));
        }
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [jobId, activePage]);

  useEffect(() => {
    const saved = window.localStorage.getItem("dwf_ui_theme");
    if (saved === "light" || saved === "dark") {
      setTheme(saved);
    } else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches) {
      // No explicit user choice yet — follow the OS/browser preference
      // instead of always defaulting to dark.
      setTheme("light");
    }

    // One-time cleanup: this used to be where the landing page's stale-name bug
    // came from (see deriveFirstNameFromSession) - drop it so it doesn't linger.
    window.localStorage.removeItem("dwf_user_first_name");
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    window.localStorage.setItem("dwf_ui_theme", theme);
  }, [theme]);

  useEffect(() => {
    const genericUser = t("common.user");
    let phraseIndex = 0, charIndex = 0, deleting = false, pauseTicks = 0;
    let currentPhrase = `${GREETINGS[phraseIndex]} ${(firstName || genericUser).trim() || genericUser}`;
    setWelcomeText("");

    const tick = window.setInterval(() => {
      const name = (firstName || genericUser).trim() || genericUser;
      const phrase = `${GREETINGS[phraseIndex]} ${name}`;
      if (phrase !== currentPhrase) currentPhrase = phrase;

      if (!deleting) {
        charIndex = Math.min(charIndex + 1, phrase.length);
        setWelcomeText(phrase.slice(0, charIndex));
        if (charIndex >= phrase.length) {
          pauseTicks += 1;
          if (pauseTicks >= 20) { deleting = true; pauseTicks = 0; }
        }
      } else {
        charIndex = Math.max(charIndex - 1, 0);
        setWelcomeText(phrase.slice(0, charIndex));
        if (charIndex === 0) {
          deleting = false;
          phraseIndex = (phraseIndex + 1) % GREETINGS.length;
          currentPhrase = `${GREETINGS[phraseIndex]} ${name}`;
        }
      }
    }, 115);

    return () => window.clearInterval(tick);
  }, [firstName, t]);

  async function uploadFile(file, title) {
    const form = new FormData();
    form.append("file", file);
    if (title) form.append("title", title);
    const response = await api.post(`/upload`, form, {
      headers: { "Content-Type": "multipart/form-data" },
    });
    return response.data;
  }

  async function startProcessing(id) {
    const response = await api.post(`/process/${id}`);
    return response.data;
  }

  async function pollStatus(id) {
    const response = await api.get(`/status/${id}`);
    return response.data;
  }

  // Lightweight dashboard data only (small top-level fields) - never the full multi-GB
  // artifacts. Data Viewer tabs are fetched separately, lazily, per tab (see JsonViewer).
  async function fetchSummary(id) {
    const response = await api.get(`/results/${id}/summary`);
    return response.data;
  }

  async function fetchEvents(id, since = 0) {
    const response = await api.get(`/events/${id}`, {
      params: { since, limit: 200 },
    });
    return response.data;
  }

  const handleUpload = async (title) => {
    if (!selectedFile) return;
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
    pollInFlightRef.current = false;
    setBusy(true); setMessage(""); setResults(null); setEvents([]); lastEventSeqRef.current = 0;
    setRagStatus({ status: "not_started", chunk_count: 0 });
    setAutoOpenEmailModal(false);
    progressSamplesRef.current = [];

    try {
      const uploaded = await uploadFile(selectedFile, title);
      setJobId(uploaded.job_id);
      setStatusData({ status: "uploaded", progress: 0, stage: "Uploading", errors: [] });
      await startProcessing(uploaded.job_id);
      setStatusData({ status: "processing", progress: 10, stage: "Uploading", errors: [] });
      progressSamplesRef.current.push({ t: Date.now(), p: 10 });
      setMessage(t("messages.pipelineStarted"));

      pollRef.current = setInterval(async () => {
        if (pollInFlightRef.current) return;
        pollInFlightRef.current = true;
        try {
          const status = await pollStatus(uploaded.job_id);
          setStatusData(status);
          // Keep a rolling window of recent samples - matches the small,
          // fixed lookback estimateEta uses, no unbounded growth on long jobs.
          progressSamplesRef.current.push({ t: Date.now(), p: status.progress ?? 0 });
          if (progressSamplesRef.current.length > 60) progressSamplesRef.current.shift();

          const eventPayload = await fetchEvents(uploaded.job_id, lastEventSeqRef.current);
          if (eventPayload?.events?.length) {
            const latestSeq = eventPayload.events[eventPayload.events.length - 1]?.seq || lastEventSeqRef.current;
            lastEventSeqRef.current = latestSeq;
            setEvents((prev) => {
              const seen = new Set(prev.map((e) => Number(e?.seq || 0)));
              const merged = [...prev];
              for (const evt of eventPayload.events) {
                const seq = Number(evt?.seq || 0);
                if (seq > 0 && !seen.has(seq)) { merged.push(evt); seen.add(seq); }
              }
              return merged;
            });
          }

          if (status.status === "completed") {
            clearInterval(pollRef.current); pollRef.current = null;
            const data = await fetchSummary(uploaded.job_id);
            setResults({ job_id: uploaded.job_id, ...data });
            // Email feature disabled for demo - see FileUpload.jsx / EmailReportButton.jsx
            // if (emailOnComplete && data?.generated_files?.compliance_report_pdf) {
            //   setAutoOpenEmailModal(true);
            // }
            const finalEvents = await fetchEvents(uploaded.job_id, 0);
            setEvents(finalEvents?.events || []);
            lastEventSeqRef.current = finalEvents?.events?.length ? finalEvents.events[finalEvents.events.length - 1].seq || 0 : 0;
            setBusy(false); setMessage(t("messages.processingComplete")); pollInFlightRef.current = false; return;
          }
          if (status.status === "failed") {
            clearInterval(pollRef.current); pollRef.current = null;
            const finalEvents = await fetchEvents(uploaded.job_id, 0);
            setEvents(finalEvents?.events || []);
            lastEventSeqRef.current = finalEvents?.events?.length ? finalEvents.events[finalEvents.events.length - 1].seq || 0 : 0;
            setBusy(false); setMessage(t("messages.processingFailed")); pollInFlightRef.current = false; return;
          }
        } catch (error) {
          clearInterval(pollRef.current); pollRef.current = null;
          setBusy(false); setMessage(error?.response?.data?.detail || t("messages.statusPollingFailed"));
        } finally { pollInFlightRef.current = false; }
      }, 1500);
    } catch (error) {
      setBusy(false); setMessage(error?.response?.data?.detail || t("messages.uploadFailed"));
    }
  };

  const eta = estimateEta(statusData, progressSamplesRef.current, lang, t);

  // Switching which run's conversation is open in Chat - reset the in-memory
  // state so the previous job's messages don't flash before the history/RAG
  // status effects (keyed on jobId) finish loading the newly selected job's.
  function handleSelectChatJob(id) {
    if (id === jobId) return;
    setJobId(id);
    setChatHistory([]);
    setExpandedSources(new Set());
    setRagStatus({ status: "not_started", chunk_count: 0 });
  }

  /* ── Page Renderers ── */

  function renderHomePage() {
    return (
      <div className="layout layout-home">
        <header className="title-block">
          <div className="title-block-main">
            <span className="title-block-eyebrow">{t("home.eyebrow")}</span>
            <h1 className="title-block-title">{t("home.title")}</h1>
            <p className="title-block-desc">{t("home.desc")}</p>
          </div>
          <div className="title-block-meta">
            <div className="title-block-field"><span>{t("home.scale")}</span><strong>NTS</strong></div>
            <div className="title-block-field"><span>{t("home.job")}</span><strong>{jobId ? jobId.slice(0, 8) : "—"}</strong></div>
            <div className="title-block-field">
              <span>{t("home.status")}</span>
              <strong className={titleBlockStatusClass(statusData?.status)}>{statusLabel(lang, statusData?.status || "idle")}</strong>
            </div>
          </div>
        </header>
        <div className="reveal-card" style={{ "--delay": "0ms" }}>
          <FileUpload
            selectedFile={selectedFile}
            onFileSelected={setSelectedFile}
            onUpload={handleUpload}
            disabled={busy}
            /* emailOnComplete/onEmailOnCompleteChange disabled for demo - see FileUpload.jsx */
          />
        </div>
        <div className="reveal-card" style={{ "--delay": "80ms" }}>
          <ProcessingStatus statusData={statusData} eta={eta} />
        </div>
        <div className="reveal-card" style={{ "--delay": "160ms" }}>
          <EntitySummary results={results} />
        </div>
        <div className="reveal-card" style={{ "--delay": "240ms" }}>
          <LiveEventLog events={events} />
        </div>
        <div className="reveal-card reveal-card-full" style={{ "--delay": "320ms" }}>
          <DownloadableFiles
            results={results}
            autoOpenEmail={autoOpenEmailModal}
            onAutoOpenEmailHandled={() => setAutoOpenEmailModal(false)}
          />
        </div>
        {/* Same per-run artifacts as the sheet index above, but sliced per storey - renders
            nothing until a run has finished, since `results` is only set then. */}
        <div className="reveal-card reveal-card-full" style={{ "--delay": "400ms" }}>
          <FloorExplorer jobId={results?.job_id} />
        </div>
      </div>
    );
  }

  function renderDocumentsPage() {
    return (
      <div className="layout layout-single">
        <header className="title-block">
          <div className="title-block-main">
            <span className="title-block-eyebrow">{t("docs.eyebrow")}</span>
            <h1 className="title-block-title">{t("docs.title")}</h1>
            <p className="title-block-desc">{t("docs.desc")}</p>
          </div>
          <div className="title-block-meta">
            <div className="title-block-field"><span>{t("docs.view")}</span><strong>{docsTab === "scans" ? t("docs.scansTab") : t("docs.faqTab")}</strong></div>
            <div className="title-block-field"><span>{t("docs.date")}</span><strong>{new Date().toLocaleDateString([], { month: "short", day: "2-digit" })}</strong></div>
          </div>
        </header>
        <section className="card reveal-card" style={{ "--delay": "0ms" }}>
          <div className="doc-tabs" role="tablist">
            <button
              type="button"
              className={`doc-tab${docsTab === "scans" ? " doc-tab-active" : ""}`}
              onClick={() => { setDocsTab("scans"); setSelectedScanId(null); }}
            >
              {t("docs.previousScansTab")}
            </button>
            <button type="button" className={`doc-tab${docsTab === "faq" ? " doc-tab-active" : ""}`} onClick={() => setDocsTab("faq")}>{t("docs.faqDocumentsTab")}</button>
          </div>
          {docsTab === "scans" ? (
            selectedScanId ? (
              <ScanDetail jobId={selectedScanId} onBack={() => setSelectedScanId(null)} />
            ) : (
              <ScanList onSelect={setSelectedScanId} />
            )
          ) : (
            <div className="faq-docs-panel">
              <p className="faq-note">{t("docs.faqNote")} <a href={FAQ_DOCS_URL} target="_blank" rel="noreferrer">{FAQ_DOCS_URL}</a></p>
              <iframe title={t("docs.faqDocumentsTab")} src={FAQ_DOCS_URL} className="faq-frame" />
            </div>
          )}
        </section>
      </div>
    );
  }

  function renderProfilePage() {
    return (
      <div className="layout layout-single">
        <section className="card reveal-card" style={{ "--delay": "0ms" }}>
          <h2>{t("profile.title")}</h2>
          <p className="muted" style={{ fontSize: "0.82rem" }}>{t("profile.subtitle")}</p>
          <div className="profile-placeholder">
            <div className="profile-avatar" aria-hidden="true">{(firstName || t("common.user")).slice(0, 1).toUpperCase()}</div>
            <div>
              <strong style={{ fontSize: "0.88rem" }}>{t("profile.authModule")}</strong>
              <p className="muted" style={{ margin: "2px 0 0", fontSize: "0.79rem" }}>{t("profile.signedInAs", { email: session?.user?.email })}</p>
              <button type="button" className="button" onClick={() => supabase.auth.signOut()} style={{ marginTop: "8px" }}>
                {t("profile.signOut")}
              </button>
            </div>
          </div>
          <p className="muted" style={{ margin: "10px 0 0", fontSize: "0.77rem" }}>
            {t("profile.welcomeNote", {
              firstName,
              suffix: session?.user?.user_metadata?.full_name ? "" : t("profile.welcomeNoteEmailSuffix"),
            })}
          </p>
        </section>
      </div>
    );
  }

  function renderChatPage() {
    const sidebar = (
      <ChatJobList activeJobId={jobId} onSelect={handleSelectChatJob} refreshKey={statusData.status} />
    );

    const titleBlock = (
      <header className="title-block">
        <div className="title-block-main">
          <span className="title-block-eyebrow">{t("chat.eyebrow")}</span>
          <h1 className="title-block-title">{t("chat.askTitle")}</h1>
          <p className="title-block-desc">{t("chat.askDesc")}</p>
        </div>
        <div className="title-block-meta">
          <div className="title-block-field"><span>{t("chat.job")}</span><strong>{jobId ? jobId.slice(0, 8) : "—"}</strong></div>
          <div className="title-block-field">
            <span>{t("chat.index")}</span>
            <strong className={titleBlockStatusClass(ragStatus.status)}>{statusLabel(lang, ragStatus.status)}</strong>
          </div>
          <div className="title-block-field"><span>{t("chat.chunks")}</span><strong>{ragStatus.chunk_count ?? 0}</strong></div>
        </div>
      </header>
    );

    if (!jobId) {
      return (
        <div className="layout layout-single chat-layout">
          {titleBlock}
          {sidebar}
          <section className="card reveal-card chat-main" style={{ "--delay": "0ms" }}>
            <h2>{t("chat.title")}</h2>
            <p className="muted" style={{ fontSize: "0.82rem" }}>
              {t("chat.selectPrompt")}
            </p>
          </section>
        </div>
      );
    }

    if (ragStatus.status === "not_started" || ragStatus.status === "ingesting") {
      return (
        <div className="layout layout-single chat-layout">
          {titleBlock}
          {sidebar}
          <section className="card reveal-card chat-card chat-main" style={{ "--delay": "0ms" }}>
            <div className="chat-waiting">
              <span className={`chat-status-dot ${ragStatus.status === "ingesting" ? "chat-status-ingesting" : "chat-status-pending"}`} />
              <p className="muted" style={{ margin: 0, fontSize: "0.83rem" }}>
                {ragStatus.status === "ingesting"
                  ? t("chat.indexing")
                  : t("chat.waitingPipeline")}
              </p>
            </div>
          </section>
        </div>
      );
    }

    if (ragStatus.status === "failed") {
      return (
        <div className="layout layout-single chat-layout">
          {titleBlock}
          {sidebar}
          <section className="card reveal-card chat-main" style={{ "--delay": "0ms" }}>
            <h2>{t("chat.title")}</h2>
            <p className="muted" style={{ fontSize: "0.82rem" }}>{t("chat.failed")}</p>
          </section>
        </div>
      );
    }

    async function handleSend() {
      const text = chatInput.trim();
      if (!text || chatLoading) return;
      const userMsg = { role: "user", content: text };
      const newHistory = [...chatHistory, userMsg];
      setChatHistory(newHistory); setChatInput(""); setChatLoading(true);
      try {
        const { data } = await api.post(`/chat/${jobId}`, {
          message: text,
          history: chatHistory.map((m) => ({ role: m.role, content: m.content })),
        });
        setChatHistory([...newHistory, { role: "assistant", content: data.answer, sources: data.sources || [] }]);
      } catch (e) {
        setChatHistory([...newHistory, { role: "assistant", content: t("chat.errorPrefix", { detail: e?.response?.data?.detail || t("chat.noResponse") }), sources: [] }]);
      } finally { setChatLoading(false); }
    }

    return (
      <div className="layout layout-single chat-layout">
        {titleBlock}
        {sidebar}
        <section className="card reveal-card chat-card chat-main" style={{ "--delay": "0ms" }}>
          <div className="chat-header">
            <h2>{t("chat.conversation")}</h2>
            <span className="chat-badge">{t("chat.chunksIndexed", { count: ragStatus.chunk_count })}</span>
          </div>

          <div className="chat-messages">
            {chatHistory.length === 0 && (
              <p className="chat-empty">{t("chat.emptyPrompt")}</p>
            )}
            {chatHistory.map((msg, i) => (
              <div key={i} className={`chat-bubble chat-bubble-${msg.role}`}>
                <p className="chat-bubble-text">{msg.content}</p>
                {msg.sources?.length > 0 && (
                  <div className="chat-sources">
                    <button
                      type="button"
                      className="chat-sources-toggle"
                      onClick={() => setExpandedSources((prev) => {
                        const next = new Set(prev);
                        next.has(i) ? next.delete(i) : next.add(i);
                        return next;
                      })}
                    >
                      {expandedSources.has(i)
                        ? t("chat.hideSources", { sources: formatSourcesCount(lang, msg.sources.length) })
                        : t("chat.showSources", { sources: formatSourcesCount(lang, msg.sources.length) })}
                    </button>
                    {expandedSources.has(i) && (
                      <div className="chat-sources-list">
                        {msg.sources.map((s, j) => (
                          <div key={j} className="chat-source-item">
                            <div className="chat-source-meta-row">
                              <span className="chat-source-type">{s.chunk_type}</span>
                              {s.entity_id && <span className="chat-source-meta">{s.entity_id}</span>}
                              {s.page_id   && <span className="chat-source-meta">{s.page_id}</span>}
                              {s.rule_id   && <span className="chat-source-meta">{s.rule_id}</span>}
                            </div>
                            <p className="chat-source-text">{s.text_snippet}</p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
            {chatLoading && (
              <div className="chat-bubble-loading">
                <span className="typing-dot" />
                <span className="typing-dot" />
                <span className="typing-dot" />
              </div>
            )}
            <div ref={chatBottomRef} />
          </div>

          <div className="chat-input-row">
            <input
              className="chat-input"
              value={chatInput}
              onChange={(e) => setChatInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); handleSend(); } }}
              placeholder={t("chat.inputPlaceholder")}
              disabled={chatLoading}
            />
            <button type="button" className="button" onClick={handleSend} disabled={chatLoading || !chatInput.trim()}>
              {t("common.send")}
            </button>
          </div>
        </section>
      </div>
    );
  }

  function renderLandingPage() {
    return (
      <main className="landing-screen reveal-card" style={{ "--delay": "0ms" }}>
        <div className="landing-toggle-group">
          <button
            type="button"
            className="topnav-action-btn landing-theme-toggle"
            onClick={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
            aria-label={theme === "dark" ? t("nav.switchToLight") : t("nav.switchToDark")}
          >
            {theme === "dark" ? <IconMoon /> : <IconSun />}
          </button>
          <button
            type="button"
            className="topnav-action-btn landing-lang-toggle"
            onClick={toggleLang}
            aria-label={lang === "ar" ? t("nav.switchToEnglish") : t("nav.switchToArabic")}
          >
            {t("nav.langToggleLabel")}
          </button>
        </div>
        <section className="landing-full">
          <h2 className="welcome-dynamic" aria-live="polite">
            {welcomeText}
            <BlinkingCaret />
          </h2>
          <p className="landing-subtitle">{t("landing.subtitle")}</p>
          <div className="landing-actions">
            <button
              type="button"
              className="btn btn-primary btn-lg"
              onClick={handleStartScanClick}
            >
              {t("landing.startScan")}
            </button>
          </div>
        </section>
      </main>
    );
  }

  function renderPage() {
    if (activePage === PAGES.DOCS)    return renderDocumentsPage();
    if (activePage === PAGES.CHAT)    return renderChatPage();
    if (activePage === PAGES.PROFILE) return renderProfilePage();
    return renderHomePage();
  }

  // Start a Scan plays a brief warp-tunnel transition before actually
  // switching screens — the real navigation happens at the animation's
  // midpoint (still fully covered by the overlay), not on click.
  function goToScanEntryPoint() {
    if (session) {
      setShowBootLanding(false);
      setActivePage(PAGES.HOME);
    } else {
      setAuthIntent(true);
    }
  }

  function handleStartScanClick() {
    if (warping) return;
    setWarping(true);
    window.setTimeout(() => setWarping(false), WARP_DURATION_MS + 100);
  }

  function renderShell() {
    if (authLoading) {
      return <div className="app-shell">{t("common.loading")}</div>;
    }

    // The welcome page is public and always shown first, regardless of auth
    // state — "Start a Scan" is the single entry point that then branches to
    // sign-in/sign-up (authIntent) or straight to the dashboard.
    if (showBootLanding && !authIntent) {
      return (
        <div className="app-shell landing-shell">
          <VideoBackground theme={theme} />
          {renderLandingPage()}
        </div>
      );
    }

    if (!session) {
      return (
        <div className="app-shell auth-shell">
          <AmbientBackground variant="compact" />
          <AuthForm />
        </div>
      );
    }

    if (isRecovery) {
      return (
        <div className="app-shell auth-shell">
          <AmbientBackground variant="compact" />
          <ResetPasswordForm onDone={() => setIsRecovery(false)} />
        </div>
      );
    }

    /* ── App Shell ── */
    return (
    <div className="app-shell">
      <AmbientBackground variant="full" />

      {/* ── Mobile drawer ── */}
      {menuOpen && (
        <div className="mobile-drawer" onClick={() => setMenuOpen(false)}>
          <div className="mobile-drawer-panel" onClick={(e) => e.stopPropagation()}>
            <div className="mobile-drawer-header">
              <div className="topnav-logo-mark" aria-hidden="true">
                <svg width="15" height="15" viewBox="0 0 15 15" fill="none" stroke="white" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                  <rect x="1.5" y="1.5" width="12" height="12" rx="1.5"/>
                  <polyline points="1.5,6.5 7.5,6.5 7.5,1.5"/>
                  <line x1="7.5" y1="9.5" x2="7.5" y2="13.5"/>
                </svg>
              </div>
              <div className="topnav-logo-text">
                {t("brand.name")}
                <span className="topnav-logo-sub">{t("brand.tagline")}</span>
              </div>
              <button className="mobile-drawer-close" onClick={() => setMenuOpen(false)} aria-label={t("nav.closeMenu")}>
                <IconX />
              </button>
            </div>

            <nav className="mobile-drawer-nav">
              {MENU_ITEMS.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  className={`mobile-drawer-item${activePage === item.key ? " mobile-drawer-item-active" : ""}`}
                  onClick={() => setActivePage(item.key)}
                >
                  <span className="mobile-drawer-icon">{NAV_ICONS[item.key]}</span>
                  {t(item.labelKey)}
                  {item.key === PAGES.CHAT && ragStatus.status === "ready" && activePage !== PAGES.CHAT ? (
                    <span className="chat-ready-badge" aria-label={t("nav.chatAssistantReady")}>{t("nav.chatReady")}</span>
                  ) : null}
                </button>
              ))}
            </nav>

            <div className="mobile-drawer-footer">
              <button
                type="button"
                className="mobile-drawer-item"
                onClick={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
              >
                <span className="mobile-drawer-icon">{theme === "dark" ? <IconMoon /> : <IconSun />}</span>
                {theme === "dark" ? t("nav.lightMode") : t("nav.darkMode")}
              </button>
              <button
                type="button"
                className="mobile-drawer-item"
                onClick={toggleLang}
              >
                <span className="mobile-drawer-icon" aria-hidden="true" style={{ fontSize: "0.7rem", fontWeight: 700 }}>{t("nav.langToggleLabel")}</span>
                {lang === "ar" ? t("nav.switchToEnglish") : t("nav.switchToArabic")}
              </button>
              <button
                type="button"
                className={`mobile-drawer-item${activePage === PAGES.PROFILE ? " mobile-drawer-item-active" : ""}`}
                onClick={() => setActivePage(PAGES.PROFILE)}
              >
                <span className="mobile-drawer-icon"><IconUser /></span>
                {firstName || t("common.user")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── Floating top nav ── */}
      <nav className="topnav" aria-label={t("nav.mainNavigation")}>
        <div className="topnav-logo">
          <div className="topnav-logo-mark" aria-hidden="true">
            <svg width="15" height="15" viewBox="0 0 15 15" fill="none" stroke="white" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="7.5" cy="2.5" r="1" fill="white" stroke="none"/>
              <path d="M7.5 3.6 2.6 12.8" />
              <path d="M7.5 3.6 12.4 12.8" />
              <path d="M4.7 8.3h5.6" />
            </svg>
          </div>
          <div className="topnav-logo-text">
            {t("brand.name")}
            <span className="topnav-logo-sub">{t("brand.tagline")}</span>
          </div>
        </div>

        <div className="topnav-items">
          {MENU_ITEMS.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`topnav-item${activePage === item.key ? " topnav-item-active" : ""}`}
              onClick={() => setActivePage(item.key)}
            >
              <span className="topnav-item-icon">{NAV_ICONS[item.key]}</span>
              {t(item.labelKey)}
              {item.key === PAGES.CHAT && ragStatus.status === "ready" && activePage !== PAGES.CHAT ? (
                <span className="chat-ready-badge" aria-label={t("nav.chatAssistantReady")}>{t("nav.chatReady")}</span>
              ) : null}
            </button>
          ))}
        </div>

        {statusData?.status && statusData.status !== "idle" && (
          <div className={`topnav-status chip-${statusData.status}`}>
            <span className="status-dot" />
            {statusLabel(lang, statusData.status)}
            {statusData.status === "processing" && ` · ${statusData.progress}%`}
          </div>
        )}

        <div className="topnav-actions">
          <button
            type="button"
            className="topnav-action-btn"
            onClick={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
            aria-label={theme === "dark" ? t("nav.switchToLight") : t("nav.switchToDark")}
          >
            {theme === "dark" ? <IconMoon /> : <IconSun />}
          </button>
          <button
            type="button"
            className="topnav-action-btn lang-toggle-btn"
            onClick={toggleLang}
            aria-label={lang === "ar" ? t("nav.switchToEnglish") : t("nav.switchToArabic")}
          >
            {t("nav.langToggleLabel")}
          </button>
          <button
            type="button"
            className={`topnav-profile-btn${activePage === PAGES.PROFILE ? " topnav-item-active" : ""}`}
            onClick={() => setActivePage(PAGES.PROFILE)}
            aria-label={t("nav.profileAria")}
          >
            <span className="topnav-avatar" aria-hidden="true">{(firstName || t("common.user")).slice(0, 1).toUpperCase()}</span>
            <span className="topnav-profile-name">{firstName || t("common.user")}</span>
          </button>
          <button
            type="button"
            className="topnav-hamburger"
            onClick={() => setMenuOpen(true)}
            aria-label={t("nav.openMenu")}
          >
            <IconMenu />
          </button>
        </div>
      </nav>

      {/* ── Page content ── */}
      <main className="page-content">
        <div key={activePage} className="page-transition-root">
          {renderPage()}
        </div>
      </main>

      <footer className="footer">
        <span>{jobId ? t("footer.job", { id: jobId }) : t("footer.noActiveJob")}</span>
        <span>{message}</span>
      </footer>
    </div>
    );
  }

  return (
    <>
      {renderShell()}
      <WarpTransition active={warping} onMidpoint={goToScanEntryPoint} />
    </>
  );
}

export default App;