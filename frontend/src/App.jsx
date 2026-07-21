import { useEffect, useRef, useState } from "react";
import api from "./apiClient";
import EntitySummary from "./components/EntitySummary";
import FileUpload from "./components/FileUpload";
import JsonViewer from "./components/JsonViewer";
import LiveEventLog from "./components/LiveEventLog";
import { supabase } from "./supabaseClient";
import AuthForm from "./components/AuthForm";
import ResetPasswordForm from "./components/ResetPasswordForm";
import ProcessingStatus from "./components/ProcessingStatus";

const FAQ_DOCS_URL = import.meta.env.VITE_FAQ_DOCS_URL || "http://localhost:8001";
const PAGES = {
  HOME: "home",
  JSON: "json",
  DOCS: "documents",
  PROFILE: "profile",
};

const GREETINGS = [
  "Welcome",
  "Willkommen",
  "Marhaba",
  "Bienvenido",
  "Bonjour",
  "Benvenuto",
  "Namaste",
  "Shalom",
  "Konnichiwa",
  "Yo\u014dkoso",
  "\u3088\u3046\u3053\u305d",
  "Ni Hao",
  "\u6b22\u8fce",
  "Ola",
  "Sawatdee",
  "Privet",
  "Merhaba",
  "Ahlan",
  "Karibu",
  "Dobro dosli",
];

const MENU_ITEMS = [
  { key: PAGES.HOME, label: "Home", short: "H" },
  { key: PAGES.JSON, label: "Data Viewer", short: "J" },
  { key: PAGES.DOCS, label: "Documents", short: "D" },
];

function formatEtaDuration(totalSeconds) {
  const safeSeconds = Math.max(0, Math.round(totalSeconds));
  const minutes = Math.ceil(safeSeconds / 60);
  if (minutes < 1) return "< 1 min";
  if (minutes < 60) return `~${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const remainingMinutes = minutes % 60;
  if (remainingMinutes === 0) return `~${hours}h`;
  return `~${hours}h ${remainingMinutes}m`;
}

function estimateEta(statusData, events) {
  if (statusData?.status !== "processing") return null;
  if (!Array.isArray(events) || !events.length) {
    return {
      text: "Calculating...",
      seconds: null,
      confidence: {
        score: 0,
        label: "Pending",
        sampleCount: 0,
      },
    };
  }

  const benchmarkEvents = events.filter((evt) => evt?.message === "Relationship benchmark statistics");
  const usableBenchmarks = benchmarkEvents.filter(
    (evt) => (evt?.details?.candidate_pairs || 0) >= 100000 && (evt?.details?.engine_time_seconds || 0) > 0,
  );

  const throughputValues = usableBenchmarks.map(
    (evt) => evt.details.candidate_pairs / evt.details.engine_time_seconds,
  );
  if (!throughputValues.length) {
    return {
      text: "Calculating...",
      seconds: null,
      confidence: {
        score: 0.2,
        label: "Low",
        sampleCount: 0,
      },
    };
  }

  const avgThroughput = throughputValues.reduce((sum, value) => sum + value, 0) / throughputValues.length;
  const avgPageSeconds = usableBenchmarks.reduce((sum, evt) => sum + evt.details.engine_time_seconds, 0) / usableBenchmarks.length;
  const sampleCount = usableBenchmarks.length;

  let latestPageBegin = null;
  let currentRelationStart = null;
  const relationCompletedByPage = new Set();

  for (const evt of events) {
    if (evt?.message === "Normalize directory page begin" && evt?.details?.index && evt?.details?.total) {
      latestPageBegin = evt;
    }
    if (evt?.message === "Relationship detection started" && evt?.details?.page_id) {
      currentRelationStart = evt;
    }
    if (evt?.message === "Relationship detection complete" && evt?.details?.page_id) {
      relationCompletedByPage.add(evt.details.page_id);
    }
  }

  if (!latestPageBegin) return null;

  const currentIndex = latestPageBegin.details.index;
  const totalPages = latestPageBegin.details.total;
  let futurePages = Math.max(0, totalPages - currentIndex);
  let remainingCurrentSeconds = 0;

  if (currentRelationStart && !relationCompletedByPage.has(currentRelationStart.details.page_id)) {
    const entityCount = currentRelationStart.details.entities || 0;
    const estimatedPairs = (entityCount * Math.max(0, entityCount - 1)) / 2;
    const startedAt = new Date(currentRelationStart.timestamp).getTime();
    const elapsedSeconds = Number.isFinite(startedAt) ? Math.max(0, (Date.now() - startedAt) / 1000) : 0;
    const processedPairs = elapsedSeconds * avgThroughput;
    remainingCurrentSeconds = Math.max(0, (estimatedPairs - processedPairs) / avgThroughput);
  } else {
    futurePages += 1;
  }

  const remainingSeconds = remainingCurrentSeconds + (futurePages * avgPageSeconds);
  const etaAt = new Date(Date.now() + remainingSeconds * 1000);
  const etaClock = etaAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  let confidenceScore = 0.35;
  if (sampleCount >= 4) {
    confidenceScore = 0.85;
  } else if (sampleCount >= 2) {
    confidenceScore = 0.62;
  }
  if (remainingCurrentSeconds > 0 && remainingCurrentSeconds < 120) {
    confidenceScore = Math.max(0.45, confidenceScore - 0.1);
  }

  let confidenceLabel = "Low";
  if (confidenceScore >= 0.75) {
    confidenceLabel = "High";
  } else if (confidenceScore >= 0.55) {
    confidenceLabel = "Medium";
  }

  return {
    text: `${formatEtaDuration(remainingSeconds)} (ETA ${etaClock})`,
    seconds: remainingSeconds,
    confidence: {
      score: confidenceScore,
      label: confidenceLabel,
      sampleCount,
    },
  };
}

function App() {
  const [activePage, setActivePage] = useState(PAGES.HOME);
  const [showBootLanding, setShowBootLanding] = useState(true);
  const [docsTab, setDocsTab] = useState("recent");
  const [theme, setTheme] = useState("light");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [firstName, setFirstName] = useState("User");
  const [firstNameInput, setFirstNameInput] = useState("User");
  const [welcomeText, setWelcomeText] = useState(`${GREETINGS[0]} User`);
  const [selectedFile, setSelectedFile] = useState(null);
  const [jobId, setJobId] = useState("");
  const [statusData, setStatusData] = useState({ status: "idle", progress: 0, stage: "Uploading", errors: [] });
  const [results, setResults] = useState(null);
  const [events, setEvents] = useState([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [session, setSession] = useState(null);
const [isRecovery, setIsRecovery] = useState(false);
  const [authLoading, setAuthLoading] = useState(true);

  const pollRef = useRef(null);
  const lastEventSeqRef = useRef(0);
  const pollInFlightRef = useRef(false);

  useEffect(() => {
    return () => {
      if (pollRef.current) {
        clearInterval(pollRef.current);
      }
    };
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
    const saved = window.localStorage.getItem("dwf_ui_theme");
    if (saved === "light" || saved === "dark") {
      setTheme(saved);
    }

    const savedName = (window.localStorage.getItem("dwf_user_first_name") || "").trim();
    if (savedName) {
      setFirstName(savedName);
      setFirstNameInput(savedName);
    }
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    window.localStorage.setItem("dwf_ui_theme", theme);
  }, [theme]);

  useEffect(() => {
    let phraseIndex = 0;
    let charIndex = 0;
    let deleting = false;
    let pauseTicks = 0;
    let currentPhrase = `${GREETINGS[phraseIndex]} ${(firstName || "User").trim() || "User"}`;
    setWelcomeText("");

    const tick = window.setInterval(() => {
      const name = (firstName || "User").trim() || "User";
      const phrase = `${GREETINGS[phraseIndex]} ${name}`;
      if (phrase !== currentPhrase) {
        currentPhrase = phrase;
      }

      if (!deleting) {
        charIndex = Math.min(charIndex + 1, phrase.length);
        setWelcomeText(phrase.slice(0, charIndex));
        if (charIndex >= phrase.length) {
          pauseTicks += 1;
          if (pauseTicks >= 20) {
            deleting = true;
            pauseTicks = 0;
          }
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

    return () => {
      window.clearInterval(tick);
    };
  }, [firstName]);

  function saveFirstName() {
    const normalized = (firstNameInput || "").trim() || "User";
    setFirstName(normalized);
    setFirstNameInput(normalized);
    window.localStorage.setItem("dwf_user_first_name", normalized);
    setMessage(`Welcome name updated: ${normalized}`);
  }

  async function uploadFile(file) {
    const form = new FormData();
    form.append("file", file);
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

  async function fetchResults(id) {
    const response = await api.get(`/results/${id}`);
    return response.data;
  }

  async function fetchEvents(id, since = 0) {
    const response = await api.get(`/events/${id}`, {
      params: { since, limit: 200 },
    });
    return response.data;
  }

  const handleUpload = async () => {
    if (!selectedFile) return;

    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
    pollInFlightRef.current = false;

    setBusy(true);
    setMessage("");
    setResults(null);
    setEvents([]);
    lastEventSeqRef.current = 0;

    try {
      const uploaded = await uploadFile(selectedFile);
      setJobId(uploaded.job_id);
      setStatusData({ status: "uploaded", progress: 0, stage: "Uploading", errors: [] });

      await startProcessing(uploaded.job_id);
      setStatusData({ status: "processing", progress: 10, stage: "Uploading", errors: [] });
      setMessage("Pipeline started.");

      pollRef.current = setInterval(async () => {
        if (pollInFlightRef.current) {
          return;
        }
        pollInFlightRef.current = true;
        try {
          const status = await pollStatus(uploaded.job_id);
          setStatusData(status);

          const eventPayload = await fetchEvents(uploaded.job_id, lastEventSeqRef.current);
          if (eventPayload?.events?.length) {
            const latestSeq = eventPayload.events[eventPayload.events.length - 1]?.seq || lastEventSeqRef.current;
            lastEventSeqRef.current = latestSeq;
            setEvents((prev) => {
              const seen = new Set(prev.map((evt) => Number(evt?.seq || 0)));
              const merged = [...prev];
              for (const evt of eventPayload.events) {
                const seq = Number(evt?.seq || 0);
                if (seq > 0 && !seen.has(seq)) {
                  merged.push(evt);
                  seen.add(seq);
                }
              }
              return merged;
            });
          }

          if (status.status === "completed") {
            clearInterval(pollRef.current);
            pollRef.current = null;
            const data = await fetchResults(uploaded.job_id);
            setResults(data);
            const finalEvents = await fetchEvents(uploaded.job_id, 0);
            setEvents(finalEvents?.events || []);
            lastEventSeqRef.current = finalEvents?.events?.length
              ? finalEvents.events[finalEvents.events.length - 1].seq || 0
              : 0;
            setBusy(false);
            setMessage("Processing complete.");
            pollInFlightRef.current = false;
            return;
          }

          if (status.status === "failed") {
            clearInterval(pollRef.current);
            pollRef.current = null;
            const finalEvents = await fetchEvents(uploaded.job_id, 0);
            setEvents(finalEvents?.events || []);
            lastEventSeqRef.current = finalEvents?.events?.length
              ? finalEvents.events[finalEvents.events.length - 1].seq || 0
              : 0;
            setBusy(false);
            setMessage("Processing failed. Check errors.");
            pollInFlightRef.current = false;
            return;
          }
        } catch (error) {
          clearInterval(pollRef.current);
          pollRef.current = null;
          setBusy(false);
          setMessage(error?.response?.data?.detail || "Status polling failed.");
        } finally {
          pollInFlightRef.current = false;
        }
      }, 1500);
    } catch (error) {
      setBusy(false);
      setMessage(error?.response?.data?.detail || "Upload failed.");
    }
  };

  const extractedInfo = results?.extracted_info || {};
  const generatedFiles = extractedInfo?.generated_files || {};
  const eta = estimateEta(statusData, events);

  function renderHomePage() {
    return (
      <main className="layout layout-home">
        <div className="reveal-card" style={{ "--delay": "0ms" }}>
          <FileUpload
            selectedFile={selectedFile}
            onFileSelected={setSelectedFile}
            onUpload={handleUpload}
            disabled={busy}
          />
        </div>

        <div className="reveal-card" style={{ "--delay": "90ms" }}>
          <ProcessingStatus statusData={statusData} eta={eta} />
        </div>

        <div className="reveal-card" style={{ "--delay": "180ms" }}>
          <EntitySummary results={results} />
        </div>

        <div className="reveal-card" style={{ "--delay": "270ms" }}>
          <LiveEventLog events={events} />
        </div>
      </main>
    );
  }

  function renderLandingPage() {
    return (
      <main className="landing-screen reveal-card" style={{ "--delay": "0ms" }}>
        <section className="landing-full">
          <p className="landing-kicker">DWF Compliance Analyzer</p>
          <h2 className="welcome-dynamic" aria-live="polite">{welcomeText}</h2>
          <p className="landing-subtitle">
            Your One Step Solution for CAD Compliance.
          </p>
          <div className="landing-actions">
            <button
              type="button"
              className="button landing-cta"
              onClick={() => {
                setShowBootLanding(false);
                setActivePage(PAGES.HOME);
              }}
            >
              Start a Scan
            </button>
            <button
              type="button"
              className="button button-secondary"
              onClick={() => {
                setShowBootLanding(false);
                setActivePage(PAGES.PROFILE);
              }}
            >
              Update Profile
            </button>
          </div>
        </section>
      </main>
    );
  }

  function renderJsonPage() {
    return (
      <main className="layout layout-single">
        <div className="reveal-card" style={{ "--delay": "0ms" }}>
          <JsonViewer results={results} />
        </div>
      </main>
    );
  }

  function renderDocumentsPage() {
    return (
      <main className="layout layout-single">
        <section className="card reveal-card" style={{ "--delay": "0ms" }}>
          <h2>Documents</h2>
          <div className="doc-tabs" role="tablist" aria-label="Document sections">
            <button
              type="button"
              className={`doc-tab ${docsTab === "recent" ? "doc-tab-active" : ""}`}
              onClick={() => setDocsTab("recent")}
            >
              Recent Processed
            </button>
            <button
              type="button"
              className={`doc-tab ${docsTab === "faq" ? "doc-tab-active" : ""}`}
              onClick={() => setDocsTab("faq")}
            >
              FAQ Documents
            </button>
          </div>

          {docsTab === "recent" ? (
            Object.keys(generatedFiles).length ? (
              <div className="doc-list">
                {Object.entries(generatedFiles).map(([key, value]) => (
                  <div key={key} className="doc-item">
                    <span className="doc-name">{key}</span>
                    <span className="doc-path">{String(value)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="muted">No generated documents yet. Run a file from Home first.</p>
            )
          ) : (
            <div className="faq-docs-panel">
              <p className="muted faq-note">
                FAQ service URL: <a href={FAQ_DOCS_URL} target="_blank" rel="noreferrer">{FAQ_DOCS_URL}</a>
              </p>
              <iframe
                title="FAQ Documents"
                src={FAQ_DOCS_URL}
                className="faq-frame"
              />
            </div>
          )}
        </section>
      </main>
    );
  }

  function renderProfilePage() {
    return (
      <main className="layout layout-single">
        <section className="card reveal-card" style={{ "--delay": "0ms" }}>
          <h2>Profile / Account</h2>
          <p className="muted">
            Placeholder page for upcoming login and account management flows.
          </p>
          <div className="profile-placeholder">
            <div className="profile-avatar" aria-hidden="true">{(firstName || "User").slice(0, 1).toUpperCase()}</div>
            <div>
              <strong>Authentication Module</strong>
              <p className="muted">Signed in as {session?.user?.email}</p>
              <button type="button" className="button" onClick={() => supabase.auth.signOut()}>
                Sign Out
              </button>
            </div>
          </div>
          <div className="profile-name-form">
            <label htmlFor="first-name-input">First Name</label>
            <div className="profile-name-row">
              <input
                id="first-name-input"
                className="search"
                value={firstNameInput}
                onChange={(e) => setFirstNameInput(e.target.value)}
                placeholder="Enter first name"
              />
              <button type="button" className="button" onClick={saveFirstName}>Save</button>
            </div>
            <p className="muted">Landing welcome text uses this saved name dynamically.</p>
          </div>
        </section>
      </main>
    );
  }

  function renderPage() {
    if (activePage === PAGES.JSON) return renderJsonPage();
    if (activePage === PAGES.DOCS) return renderDocumentsPage();
    if (activePage === PAGES.PROFILE) return renderProfilePage();
    return renderHomePage();
  }
  if (authLoading) {
  return <div className="app-shell">Loading...</div>;
}

if (!session) {
  return (
    <div className="app-shell auth-shell">
      <div className="ambient-bg" aria-hidden="true">
        <div className="blob blob-a" />
        <div className="blob blob-b" />
        <div className="grid-overlay" />
      </div>
      <AuthForm />
    </div>
  );
}

if (isRecovery) {
  return (
    <div className="app-shell auth-shell">
      <div className="ambient-bg" aria-hidden="true">
        <div className="blob blob-a" />
        <div className="blob blob-b" />
        <div className="grid-overlay" />
      </div>
      <ResetPasswordForm onDone={() => setIsRecovery(false)} />
    </div>
  );
}
  if (showBootLanding) {
    return (
      <div className="app-shell landing-shell">
        <div className="ambient-bg" aria-hidden="true">
          <div className="blob blob-a" />
          <div className="blob blob-b" />
          <div className="grid-overlay" />
        </div>
        {renderLandingPage()}
      </div>
    );
  }

  return (
    <div className={`app-shell app-shell-split ${sidebarCollapsed ? "sidebar-is-collapsed" : ""}`}>
      <div className="ambient-bg" aria-hidden="true">
        <div className="blob blob-a" />
        <div className="blob blob-b" />
        <div className="grid-overlay" />
      </div>

      <aside className={`sidebar ${sidebarCollapsed ? "sidebar-collapsed" : ""}`}>
        <div className="sidebar-header">
          {!sidebarCollapsed ? <h2 className="sidebar-title">DWF System</h2> : null}
          <button
            type="button"
            className="sidebar-collapse-btn"
            onClick={() => setSidebarCollapsed((prev) => !prev)}
            aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {sidebarCollapsed ? "Expand" : "Collapse"}
          </button>
        </div>
        {!sidebarCollapsed ? <nav className="sidebar-nav" aria-label="Main menu">
          {MENU_ITEMS.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`nav-item ${activePage === item.key ? "nav-item-active" : ""}`}
              onClick={() => setActivePage(item.key)}
              title={item.label}
            >
              <span className="nav-item-label">{sidebarCollapsed ? item.short : item.label}</span>
            </button>
          ))}
        </nav> : null}
        {!sidebarCollapsed ? <div className="sidebar-footer">
          <button
            type="button"
            className="sidebar-utility-btn"
            onClick={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
          >
            {sidebarCollapsed ? (theme === "dark" ? "Light" : "Dark") : (theme === "dark" ? "Light Mode" : "Dark Mode")}
          </button>
          <button
            type="button"
            className={`profile-nav-btn ${activePage === PAGES.PROFILE ? "profile-nav-btn-active" : ""}`}
            onClick={() => setActivePage(PAGES.PROFILE)}
            aria-label="Open account page"
            title="Profile / Account"
          >
            <span className="profile-mini-avatar" aria-hidden="true">{(firstName || "User").slice(0, 1).toUpperCase()}</span>
            {!sidebarCollapsed ? <span>Account</span> : null}
          </button>
        </div> : null}
      </aside>

      <div className="content-area">
        <header className="hero">
          <div>
            <h1>DWF Compliance Analyzer</h1>
            <p>Upload DWF files, run extraction, and inspect structured CAD JSON outputs.</p>
          </div>
          <div className="hero-metrics">
            <div className="hero-chip">
              <span>Job ID</span>
              <strong>{jobId || "-"}</strong>
            </div>
            <div className="hero-chip">
              <span>Status</span>
              <strong>{statusData?.status || "idle"}</strong>
            </div>
          </div>
        </header>

        {renderPage()}

        <footer className="footer">
          <span>Job ID: {jobId || "-"}</span>
          <span>{message}</span>
        </footer>
      </div>
    </div>
  );
}

export default App;
