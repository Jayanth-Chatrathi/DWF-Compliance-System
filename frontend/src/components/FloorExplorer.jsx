import { useEffect, useState } from "react";
import api from "../apiClient";
import { useLanguage } from "../i18n/LanguageContext";

function formatBytes(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  return `${value.toFixed(value >= 100 || unitIndex === 0 ? 0 : 1)} ${units[unitIndex]}`;
}

// A floor slice can still be tens of MB (the unassigned bucket holds everything the drawing
// places outside every plan), and the backend already refuses to inline those - but a file
// just under that limit would still lock the tab up in a <pre>. Preview a head of it and
// point at the download for the rest.
const PREVIEW_MAX_CHARS = 120000;

// The index's `name` is composed server-side and so is always English. `key` is the stable
// identifier ("ground", "view-03", "unassigned"), which is what gets translated here; the
// server's name is the fallback for a storey vocabulary the string table doesn't cover yet.
function floorLabel(entry, t) {
  const names = t("floors.floorNames");
  if (names[entry.key]) return names[entry.key];
  const view = /^view-(\d+)$/.exec(entry.key);
  if (view) return t("floors.unnamedView", { number: Number(view[1]) + 1 });
  return entry.name;
}

function IconChevron({ open }) {
  return (
    <svg
      width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"
      style={{ transform: open ? "rotate(90deg)" : "none", transition: "transform 160ms" }}
    >
      <polyline points="9 18 15 12 9 6" />
    </svg>
  );
}

/**
 * Pick a storey, see only that storey's JSON.
 *
 * Every artifact the pipeline writes covers the whole sheet, so all the floors are mixed
 * together in each one. The backend (backend_python/floors/) slices them per drawn storey; this
 * is the picker over that result. Floors come from the drawing's own plan views, so a run whose
 * plot geometry never reconciled has none - the index says why, and that reason is shown rather
 * than an empty list.
 */
function FloorExplorer({ jobId }) {
  const { t } = useLanguage();
  const [index, setIndex] = useState({ loading: true, error: null, data: null });
  const [selected, setSelected] = useState(null);
  const [openArtifact, setOpenArtifact] = useState(null);
  const [preview, setPreview] = useState({ loading: false, error: null, text: "", tooLarge: false, sizeBytes: 0 });

  useEffect(() => {
    if (!jobId) {
      setIndex({ loading: false, error: null, data: null });
      return undefined;
    }
    let cancelled = false;
    setIndex({ loading: true, error: null, data: null });
    setSelected(null);
    setOpenArtifact(null);

    api
      .get(`/results/${jobId}/floors`)
      .then(({ data }) => {
        if (cancelled) return;
        setIndex({ loading: false, error: null, data });
        setSelected(data?.floors?.[0]?.key ?? null);
      })
      .catch((err) => {
        if (cancelled) return;
        setIndex({ loading: false, error: err?.response?.data?.detail || t("floors.loadFailed"), data: null });
      });

    return () => { cancelled = true; };
  }, [jobId, t]);

  function selectFloor(key) {
    setSelected(key);
    setOpenArtifact(null);
    setPreview({ loading: false, error: null, text: "", tooLarge: false, sizeBytes: 0 });
  }

  function toggleArtifact(artifact) {
    if (openArtifact === artifact) {
      setOpenArtifact(null);
      return;
    }
    setOpenArtifact(artifact);
    setPreview({ loading: true, error: null, text: "", tooLarge: false, sizeBytes: 0 });
    api
      .get(`/results/${jobId}/floors/${selected}/${artifact}`)
      .then(({ data }) => {
        if (data?.too_large) {
          setPreview({ loading: false, error: null, text: "", tooLarge: true, sizeBytes: data.size_bytes || 0 });
          return;
        }
        const text = JSON.stringify(data, null, 2);
        setPreview({
          loading: false,
          error: null,
          text: text.length > PREVIEW_MAX_CHARS ? text.slice(0, PREVIEW_MAX_CHARS) : text,
          tooLarge: false,
          sizeBytes: text.length,
        });
      })
      .catch((err) => {
        setPreview({
          loading: false,
          error: err?.response?.data?.detail || t("floors.previewFailed"),
          text: "", tooLarge: false, sizeBytes: 0,
        });
      });
  }

  function downloadArtifact(artifact) {
    api
      .get(`/results/${jobId}/floors/${selected}/${artifact}/download`, { responseType: "blob" })
      .then(({ data }) => {
        const url = window.URL.createObjectURL(data);
        const link = document.createElement("a");
        link.href = url;
        link.download = `${jobId}_${selected}_${artifact}.json`;
        link.click();
        window.URL.revokeObjectURL(url);
      })
      .catch(() => setPreview((prev) => ({ ...prev, error: t("floors.downloadFailed") })));
  }

  if (!jobId) return null;

  const data = index.data;
  const floors = data?.floors || [];
  const floor = floors.find((f) => f.key === selected) || null;
  const artifactLabels = t("floors.artifactLabels");
  const countLabels = t("floors.countLabels");

  return (
    <section className="card">
      <h2>{t("floors.title")}</h2>
      <p className="muted floor-intro">{t("floors.desc")}</p>

      {index.loading && <p className="muted floor-note">{t("common.loading")}</p>}
      {index.error && <p className="muted floor-note">{index.error}</p>}

      {!index.loading && !index.error && !floors.length && (
        <p className="muted floor-note">{data?.reason || t("floors.empty")}</p>
      )}

      {!!floors.length && (
        <>
          <div className="tabs floor-picker" role="tablist" aria-label={t("floors.pickerAria")}>
            {floors.map((entry) => (
              <button
                key={entry.key}
                type="button"
                role="tab"
                aria-selected={entry.key === selected}
                className={`tab floor-chip${entry.key === selected ? " tab-active" : ""}`}
                onClick={() => selectFloor(entry.key)}
              >
                <span className="floor-chip-name">{floorLabel(entry, t)}</span>
                <span className="floor-chip-count">
                  {(entry.counts?.semantic_entities ?? 0).toLocaleString()}
                </span>
              </button>
            ))}
          </div>

          {floor && (
            <>
              <div className="floor-stats">
                {Object.entries(floor.counts || {}).map(([key, value]) => (
                  <div key={key} className="floor-stat">
                    <span className="floor-stat-label">{countLabels[key] || key}</span>
                    <strong className="floor-stat-value">{Number(value).toLocaleString()}</strong>
                  </div>
                ))}
              </div>

              <p className="muted floor-note">
                {t("floors.viewIndices", { views: (floor.view_indices || []).join(", ") || "—" })}
              </p>
              {(floor.notes || []).map((note, i) => (
                <p key={i} className="muted floor-note">{note}</p>
              ))}

              <div className="schedule-wrap">
                <table className="schedule">
                  <thead>
                    <tr>
                      <th>{t("floors.colNo")}</th>
                      <th>{t("floors.colFile")}</th>
                      <th style={{ textAlign: "end" }}>{t("floors.colSize")}</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {(floor.files || []).map((file, i) => (
                      <tr key={file.artifact}>
                        <td className="schedule-index">{String(i + 1).padStart(2, "0")}</td>
                        <td className="schedule-label">
                          <span className="floor-file-name">{artifactLabels[file.artifact] || file.artifact}</span>
                          <span className="floor-file-path">{`${floor.key}/${file.filename}`}</span>
                        </td>
                        <td className="schedule-count">{formatBytes(file.size_bytes)}</td>
                        <td style={{ textAlign: "end" }}>
                          <div className="floor-actions">
                            <button
                              type="button"
                              className={`tab${openArtifact === file.artifact ? " tab-active" : ""}`}
                              onClick={() => toggleArtifact(file.artifact)}
                              aria-expanded={openArtifact === file.artifact}
                            >
                              <IconChevron open={openArtifact === file.artifact} />
                              {t("floors.view")}
                            </button>
                            <button type="button" className="tab" onClick={() => downloadArtifact(file.artifact)}>
                              {t("common.download")}
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {openArtifact && (
                <div className="floor-preview">
                  {preview.loading && <p className="muted floor-note">{t("common.loading")}</p>}
                  {preview.error && <p className="muted floor-note">{preview.error}</p>}
                  {preview.tooLarge && (
                    <p className="muted floor-note">
                      {t("floors.tooLarge", { size: formatBytes(preview.sizeBytes) })}{" "}
                      <button type="button" className="tab" onClick={() => downloadArtifact(openArtifact)}>
                        {t("common.download")}
                      </button>
                    </p>
                  )}
                  {!!preview.text && (
                    <>
                      <pre className="floor-json">{preview.text}</pre>
                      {preview.text.length >= PREVIEW_MAX_CHARS && (
                        <p className="muted floor-note">{t("floors.truncated")}</p>
                      )}
                    </>
                  )}
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}

export default FloorExplorer;
