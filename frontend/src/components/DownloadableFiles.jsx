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
      <h2>Sheet Index</h2>

      <div className="schedule-wrap">
        <table className="schedule">
          <thead>
            <tr>
              <th>No.</th>
              <th>File</th>
              <th style={{ textAlign: "right" }}>Size</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {hasCompliancePdf && (
              <tr>
                <td className="schedule-index">00</td>
                <td className="schedule-label">Compliance Report (PDF)</td>
                <td className="schedule-count">{formatBytes(generated.compliance_report_pdf?.size_bytes)}</td>
                <td style={{ textAlign: "right" }}>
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
                </td>
              </tr>
            )}
            {items.map((file, i) => (
              <tr key={file.key}>
                <td className="schedule-index">{String(i + 1).padStart(2, "0")}</td>
                <td className="schedule-label">{FILE_LABELS[file.key] || file.key}</td>
                <td className="schedule-count">{formatBytes(file.sizeBytes)}</td>
                <td style={{ textAlign: "right" }}>
                  <button type="button" className="tab" onClick={() => handleDownload(jobId, file.key)}>
                    Download
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {!items.length && !hasCompliancePdf && (
        <p className="muted" style={{ fontSize: "0.81rem" }}>No downloadable files for this scan yet.</p>
      )}
    </section>
  );
}

export default DownloadableFiles;
