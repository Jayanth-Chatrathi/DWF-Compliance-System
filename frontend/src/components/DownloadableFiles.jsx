import api from "../apiClient";
// Email feature disabled for demo - see EmailReportButton.jsx
// import EmailReportButton from "./EmailReportButton";

const FILE_LABELS = {
  dxf_semantic: "DXF Semantic",
  entity_registry: "Entity Registry",
  cad_model: "CAD Model",
  relation_graph: "Relation Graph",
  page_semantic: "Page Semantic",
  building_spatial_model: "Building Spatial Model",
  building_knowledge_model: "Building Knowledge Model",
  knowledge_graph: "Knowledge Graph",
  // Only present when the plot geometry reconciled against the certificate - the measured
  // boundary/outline behind the report's setback and coverage findings.
  site_geometry: "Site Geometry (measured)",
  processing_report: "Processing Report",
  run_manifest: "Run Manifest",
};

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

function handleDownload(jobId, key) {
  api.get(`/results/${jobId}/raw/${key}`, { responseType: "blob" }).then(({ data }) => {
    const url = window.URL.createObjectURL(data);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${jobId}_${key}.json`;
    link.click();
    window.URL.revokeObjectURL(url);
  });
}

// Downloadable JSON artifacts for the job that just finished, held only in the
// `results` state passed in from App.jsx - never persisted, so this list
// disappears on refresh/new upload and only exists while the page is loaded.
function DownloadableFiles({ results, autoOpenEmail, onAutoOpenEmailHandled }) {
  const jobId = results?.job_id;
  const generated = results?.generated_files || {};
  const hasCompliancePdf = Boolean(generated.compliance_report_pdf);
  const items = Object.entries(generated)
    .filter(([key]) => key !== "compliance_report" && key !== "compliance_report_pdf")
    .map(([key, info]) => ({ key, sizeBytes: info?.size_bytes || 0 }));

  if (!jobId) return null;

  return (
    <section className="card">
      <h2>Extracted Files</h2>

      {hasCompliancePdf && (
        <div className="doc-item scan-file-item" style={{ marginBottom: "8px" }}>
          <span className="doc-name">Compliance Report (PDF)</span>
          <span className="doc-path">{formatBytes(generated.compliance_report_pdf?.size_bytes)}</span>
          <div style={{ display: "flex", gap: "8px", justifySelf: "start" }}>
            <button type="button" className="tab" onClick={() => handleDownload(jobId, "compliance_report_pdf")}>
              Download
            </button>
            {/* Email feature disabled for demo - see EmailReportButton.jsx
            <EmailReportButton
              jobId={jobId}
              filenameHint={jobId}
              autoOpen={autoOpenEmail}
              onAutoOpenHandled={onAutoOpenEmailHandled}
            />
            */}
          </div>
        </div>
      )}

      {!items.length ? (
        !hasCompliancePdf && <p className="muted" style={{ fontSize: "0.81rem" }}>No downloadable files for this scan yet.</p>
      ) : (
        <div className="doc-list">
          {items.map((file) => (
            <div key={file.key} className="doc-item scan-file-item">
              <span className="doc-name">{FILE_LABELS[file.key] || file.key}</span>
              <span className="doc-path">{formatBytes(file.sizeBytes)}</span>
              <button type="button" className="tab" onClick={() => handleDownload(jobId, file.key)} style={{ justifySelf: "start" }}>
                Download
              </button>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export default DownloadableFiles;
