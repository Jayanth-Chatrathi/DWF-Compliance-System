import { useEffect, useState } from "react";
import api from "../apiClient";

const STATUS_LABELS = {
  completed: "completed",
  processing: "processing",
  uploaded: "uploaded",
  failed: "failed",
};

function formatTimestamp(iso) {
  if (!iso) return "Unknown date";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "Unknown date";
  return d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function ScanList({ onSelect }) {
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
  }, []);

  if (state.loading) {
    return <p className="muted" style={{ fontSize: "0.82rem" }}>Loading previous scans...</p>;
  }
  if (state.error) {
    return <p className="muted" style={{ fontSize: "0.82rem" }}>{state.error}</p>;
  }
  if (!state.scans.length) {
    return <p className="muted" style={{ fontSize: "0.82rem" }}>No scans yet. Run a file from Dashboard first.</p>;
  }

  return (
    <div className="doc-list">
      {state.scans.map((scan) => {
        const clickable = scan.status === "completed" && scan.has_compliance_report;
        return (
          <button
            type="button"
            key={scan.job_id}
            className={`doc-item scan-item${clickable ? " scan-item-clickable" : ""}`}
            onClick={() => clickable && onSelect(scan.job_id)}
            disabled={!clickable}
          >
            <span className="doc-name-row">
              <span className="doc-name">{scan.filename}</span>
              <span className="doc-jobid">{scan.job_id}</span>
            </span>
            <span className="doc-path">{formatTimestamp(scan.created_at)}</span>
            <span className={`progress-pill pill-${scan.status}`} style={{ justifySelf: "start" }}>
              {STATUS_LABELS[scan.status] || scan.status}
              {scan.status === "processing" ? ` · ${scan.progress}%` : ""}
            </span>
          </button>
        );
      })}
    </div>
  );
}

export default ScanList;
