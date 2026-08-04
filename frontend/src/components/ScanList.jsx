import { useEffect, useState } from "react";
import api from "../apiClient";
import { useLanguage } from "../i18n/LanguageContext";
import { statusLabel } from "../i18n/format";

function formatTimestamp(iso, t) {
  if (!iso) return t("common.unknownDate");
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return t("common.unknownDate");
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
  const { t, lang } = useLanguage();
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
        setState({ loading: false, error: err?.response?.data?.detail || t("scanList.failedToLoad"), scans: [] });
      });
    return () => { cancelled = true; };
  }, [t]);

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
      setState((prev) => ({ ...prev, error: err?.response?.data?.detail || t("scanList.failedToRename") }));
    } finally {
      setSaving(false);
    }
  }

  if (state.loading) {
    return <p className="muted" style={{ fontSize: "0.82rem" }}>{t("scanList.loading")}</p>;
  }
  if (state.error && !state.scans.length) {
    return <p className="muted" style={{ fontSize: "0.82rem" }}>{state.error}</p>;
  }
  if (!state.scans.length) {
    return <p className="muted" style={{ fontSize: "0.82rem" }}>{t("scanList.empty")}</p>;
  }

  return (
    <div className="schedule-wrap">
      <table className="schedule">
        <thead>
          <tr>
            <th>{t("scanList.colNo")}</th>
            <th>{t("scanList.colRunTitle")}</th>
            <th>{t("scanList.colDate")}</th>
            <th>{t("scanList.colStatus")}</th>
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
                      <button type="button" className="tab" onClick={(e) => saveEdit(e, scan.job_id)} disabled={saving}>{t("common.save")}</button>
                      <button type="button" className="tab" onClick={cancelEdit} disabled={saving}>{t("common.cancel")}</button>
                    </div>
                  ) : (
                    <span className="doc-name-row">
                      <span className="doc-name scan-title-row">
                        {scan.title || scan.filename}
                        <button
                          type="button"
                          className="scan-title-edit-btn"
                          onClick={(e) => startEdit(e, scan)}
                          aria-label={t("scanList.renameAria")}
                          title={t("scanList.renameTitle")}
                        >
                          <PencilIcon />
                        </button>
                      </span>
                      <span className="doc-jobid">{scan.job_id}</span>
                    </span>
                  )}
                </td>
                <td className="doc-path">{formatTimestamp(scan.created_at, t)}</td>
                <td>
                  <span className={`progress-pill pill-${scan.status}`}>
                    {statusLabel(lang, scan.status)}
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
