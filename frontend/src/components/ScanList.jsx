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

function PencilIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z" />
    </svg>
  );
}

function ScanList({ onSelect }) {
  const [state, setState] = useState({ loading: true, error: null, scans: [] });
  const [editingId, setEditingId] = useState(null);
  const [editValue, setEditValue] = useState("");
  const [saving, setSaving] = useState(false);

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

  function startEdit(e, scan) {
    e.stopPropagation();
    setEditingId(scan.job_id);
    setEditValue(scan.title || scan.filename);
  }

  function cancelEdit(e) {
    e?.stopPropagation();
    setEditingId(null);
    setEditValue("");
  }

  async function saveEdit(e, jobId) {
    e.stopPropagation();
    const title = editValue.trim();
    if (!title || saving) return;
    setSaving(true);
    try {
      await api.patch(`/jobs/${jobId}/title`, { title });
      setState((prev) => ({
        ...prev,
        scans: prev.scans.map((s) => (s.job_id === jobId ? { ...s, title } : s)),
      }));
      setEditingId(null);
      setEditValue("");
    } catch (err) {
      setState((prev) => ({ ...prev, error: err?.response?.data?.detail || "Failed to rename." }));
    } finally {
      setSaving(false);
    }
  }

  if (state.loading) {
    return <p className="muted" style={{ fontSize: "0.82rem" }}>Loading previous scans...</p>;
  }
  if (state.error && !state.scans.length) {
    return <p className="muted" style={{ fontSize: "0.82rem" }}>{state.error}</p>;
  }
  if (!state.scans.length) {
    return <p className="muted" style={{ fontSize: "0.82rem" }}>No scans yet. Run a file from Dashboard first.</p>;
  }

  return (
    <div className="schedule-wrap">
      <table className="schedule">
        <thead>
          <tr>
            <th>No.</th>
            <th>Run Title</th>
            <th>Date</th>
            <th>Status</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {state.scans.map((scan, i) => {
            const clickable = scan.status === "completed" && scan.has_compliance_report;
            const isEditing = editingId === scan.job_id;
            return (
              <tr
                key={scan.job_id}
                className={clickable ? "scan-item-clickable" : ""}
                onClick={() => !isEditing && clickable && onSelect(scan.job_id)}
                role={clickable ? "button" : undefined}
                tabIndex={clickable ? 0 : -1}
                onKeyDown={(e) => e.key === "Enter" && !isEditing && clickable && onSelect(scan.job_id)}
              >
                <td className="schedule-index">{String(i + 1).padStart(2, "0")}</td>
                <td className="schedule-label">
                  {isEditing ? (
                    <div className="scan-title-edit" onClick={(e) => e.stopPropagation()}>
                      <input
                        type="text"
                        className="modal-input"
                        value={editValue}
                        onChange={(e) => setEditValue(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") saveEdit(e, scan.job_id);
                          if (e.key === "Escape") cancelEdit(e);
                        }}
                        autoFocus
                        disabled={saving}
                      />
                      <button type="button" className="tab" onClick={(e) => saveEdit(e, scan.job_id)} disabled={saving}>Save</button>
                      <button type="button" className="tab" onClick={cancelEdit} disabled={saving}>Cancel</button>
                    </div>
                  ) : (
                    <span className="doc-name-row">
                      <span className="doc-name scan-title-row">
                        {scan.title || scan.filename}
                        <button
                          type="button"
                          className="scan-title-edit-btn"
                          onClick={(e) => startEdit(e, scan)}
                          aria-label="Rename run"
                          title="Rename"
                        >
                          <PencilIcon />
                        </button>
                      </span>
                      <span className="doc-jobid">{scan.job_id}</span>
                    </span>
                  )}
                </td>
                <td className="doc-path">{formatTimestamp(scan.created_at)}</td>
                <td>
                  <span className={`progress-pill pill-${scan.status}`}>
                    {STATUS_LABELS[scan.status] || scan.status}
                    {scan.status === "processing" ? ` · ${scan.progress}%` : ""}
                  </span>
                </td>
                <td></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default ScanList;
