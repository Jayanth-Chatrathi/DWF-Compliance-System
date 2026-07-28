import { useEffect, useState } from "react";
import api from "../apiClient";

function formatTimestamp(iso) {
  if (!iso) return "Unknown date";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "Unknown date";
  return d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

// Sidebar of past runs for the Chat page, Claude-style: pick a prior scan to
// reopen its (persisted, see api/db.py chat_messages) conversation instead of
// only ever being able to chat about whatever was just uploaded this session.
function ChatJobList({ activeJobId, onSelect, refreshKey }) {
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
        setState({ loading: false, error: err?.response?.data?.detail || "Failed to load scans.", scans: [] });
      });
    return () => { cancelled = true; };
  }, [refreshKey]);

  return (
    <div className="chat-sidebar">
      <h3 className="chat-sidebar-title">Previous Runs</h3>
      {state.loading ? (
        <p className="muted" style={{ fontSize: "0.78rem" }}>Loading...</p>
      ) : state.error ? (
        <p className="muted" style={{ fontSize: "0.78rem" }}>{state.error}</p>
      ) : !state.scans.length ? (
        <p className="muted" style={{ fontSize: "0.78rem" }}>No scans yet. Run a file from Dashboard first.</p>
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
                <span className="chat-sidebar-item-date">{formatTimestamp(scan.created_at)}</span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

export default ChatJobList;
