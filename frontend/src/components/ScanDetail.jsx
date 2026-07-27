import { useEffect, useState } from "react";
import ReactJson from "react-json-view";
import api from "../apiClient";

const FILE_LABELS = {
  dxf_semantic: "DXF Semantic",
  entity_registry: "Entity Registry",
  cad_model: "CAD Model",
  relation_graph: "Relation Graph",
  page_semantic: "Page Semantic",
  building_spatial_model: "Building Spatial Model",
  building_knowledge_model: "Building Knowledge Model",
  knowledge_graph: "Knowledge Graph",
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

function ScanDetail({ jobId, onBack }) {
  const [report, setReport] = useState({ loading: true, error: null, data: null });
  const [files, setFiles] = useState({ loading: true, error: null, items: [] });

  useEffect(() => {
    let cancelled = false;
    setReport({ loading: true, error: null, data: null });
    setFiles({ loading: true, error: null, items: [] });

    api
      .get(`/results/${jobId}/raw/compliance_report`)
      .then(({ data }) => { if (!cancelled) setReport({ loading: false, error: null, data }); })
      .catch((err) => {
        if (!cancelled) {
          setReport({ loading: false, error: err?.response?.data?.detail || "Compliance report not available for this scan.", data: null });
        }
      });

    api
      .get(`/results/${jobId}/summary`)
      .then(({ data }) => {
        if (cancelled) return;
        const generated = data?.generated_files || {};
        // compliance_report is shown on the left already - only list the other
        // artifacts here, each as a download-only entry with its file size.
        const items = Object.entries(generated)
          .filter(([key]) => key !== "compliance_report")
          .map(([key, info]) => ({ key, sizeBytes: info?.size_bytes || 0 }));
        setFiles({ loading: false, error: null, items });
      })
      .catch((err) => {
        if (cancelled) return;
        // Raw artifacts are temporary scratch space (see data/jobs/ TTL sweep) -
        // a 404 here almost always means they've already been cleaned up, not
        // an actual error, so don't alarm the user about it.
        const status = err?.response?.status;
        const message =
          status === 404
            ? "These files were temporary and have already been deleted. The compliance report on the left is still available."
            : err?.response?.data?.detail || "Failed to load file list.";
        setFiles({ loading: false, error: message, items: [] });
      });

    return () => { cancelled = true; };
  }, [jobId]);

  function handleDownload(key) {
    api.get(`/results/${jobId}/raw/${key}`, { responseType: "blob" }).then(({ data }) => {
      const url = window.URL.createObjectURL(data);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${jobId}_${key}.json`;
      link.click();
      window.URL.revokeObjectURL(url);
    });
  }

  return (
    <div>
      <button type="button" className="tab" onClick={onBack} style={{ marginBottom: "14px" }}>
        ← Back to scans
      </button>

      <div className="layout scan-detail-layout">
        <section>
          <h3 style={{ margin: "0 0 10px", fontSize: "0.9rem" }}>Compliance Report</h3>
          {report.loading ? (
            <p className="muted" style={{ fontSize: "0.82rem" }}>Loading compliance report...</p>
          ) : report.error ? (
            <p className="muted" style={{ fontSize: "0.82rem" }}>{report.error}</p>
          ) : (
            <div className="json-wrap">
              <ReactJson
                src={report.data || {}}
                name={false}
                collapsed={2}
                enableClipboard={false}
                displayObjectSize={true}
                displayDataTypes={false}
                theme="bright:inverted"
              />
            </div>
          )}
        </section>

        <section>
          <h3 style={{ margin: "0 0 10px", fontSize: "0.9rem" }}>Files</h3>
          {!files.loading && !files.error && files.items.length > 0 && (
            <p className="muted" style={{ fontSize: "0.78rem", marginBottom: "10px" }}>
              These raw extraction files are temporary and will be deleted after this
              session expires. Download anything you need now — only the compliance
              report itself is kept long-term.
            </p>
          )}
          {files.loading ? (
            <p className="muted" style={{ fontSize: "0.82rem" }}>Loading files...</p>
          ) : files.error ? (
            <p className="muted" style={{ fontSize: "0.82rem" }}>{files.error}</p>
          ) : !files.items.length ? (
            <p className="muted" style={{ fontSize: "0.82rem" }}>No other files for this scan.</p>
          ) : (
            <div className="doc-list">
              {files.items.map((file) => (
                <div key={file.key} className="doc-item scan-file-item">
                  <span className="doc-name">{FILE_LABELS[file.key] || file.key}</span>
                  <span className="doc-path">{formatBytes(file.sizeBytes)}</span>
                  <button type="button" className="tab" onClick={() => handleDownload(file.key)} style={{ justifySelf: "start" }}>
                    Download
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

export default ScanDetail;
