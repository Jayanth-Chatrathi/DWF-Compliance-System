import { useEffect, useState } from "react";
import api from "../apiClient";
import { useLanguage } from "../i18n/LanguageContext";

function formatTimestamp(iso, t) {
  if (!iso) return t("common.unknownDate");
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return t("common.unknownDate");
  return d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

// Sidebar of past runs for the Chat page, Claude-style: pick a prior scan to
// reopen its (persisted, see api/db.py chat_messages) conversation instead of
// only ever being able to chat about whatever was just uploaded this session.
function ChatJobList({ activeJobId, onSelect, refreshKey }) {
  const { t } = useLanguage();
  const [state, setState] = useState({ loading: true, error: null, scans: [] });

  useEffect(() => {
    let cancelled = false;
    api
      .get("/jobs")
      .then(({ data }) => {
        if (cancelled) return;
        setState({ loading: false, error: null, scans: data?.scans || [] });
      })
      .catch((err) => {
        if (cancelled) return;
        setState({ loading: false, error: err?.response?.data?.detail || t("scanList.failedToLoad"), scans: [] });
      });
    return () => { cancelled = true; };
  }, [refreshKey, t]);

  return (
    <div className="chat-sidebar">
      <h3 className="chat-sidebar-title">{t("chatSidebar.title")}</h3>
      {state.loading ? (
        <p className="muted" style={{ fontSize: "0.78rem" }}>{t("common.loading")}</p>
      ) : state.error ? (
        <p className="muted" style={{ fontSize: "0.78rem" }}>{state.error}</p>
      ) : !state.scans.length ? (
        <p className="muted" style={{ fontSize: "0.78rem" }}>{t("scanList.empty")}</p>
      ) : (
        <div className="chat-sidebar-list">
          {state.scans.map((scan) => {
            const clickable = scan.status === "completed";
            const active = scan.job_id === activeJobId;
            return (
              <button
                type="button"
                key={scan.job_id}
                className={`chat-sidebar-item${active ? " chat-sidebar-item-active" : ""}${!clickable ? " chat-sidebar-item-disabled" : ""}`}
                onClick={() => clickable && onSelect(scan.job_id)}
                disabled={!clickable}
              >
                <span className="chat-sidebar-item-name">{scan.title || scan.filename}</span>
                <span className="chat-sidebar-item-date">{formatTimestamp(scan.created_at, t)}</span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

export default ChatJobList;
