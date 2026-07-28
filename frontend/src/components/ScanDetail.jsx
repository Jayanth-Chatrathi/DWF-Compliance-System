import { useEffect, useState } from "react";
import ReactJson from "react-json-view";
import api from "../apiClient";
import EmailReportButton from "./EmailReportButton";

function ScanDetail({ jobId, onBack }) {
  const [report, setReport] = useState({ loading: true, error: null, data: null });

  useEffect(() => {
    let cancelled = false;
    setReport({ loading: true, error: null, data: null });

    api
      .get(`/results/${jobId}/raw/compliance_report`)
      .then(({ data }) => { if (!cancelled) setReport({ loading: false, error: null, data }); })
      .catch((err) => {
        if (!cancelled) {
          setReport({ loading: false, error: err?.response?.data?.detail || "Compliance report not available for this scan.", data: null });
        }
      });

    return () => { cancelled = true; };
  }, [jobId]);

  // The rendered PDF is the report as a municipal reviewer would read it; the JSON tree below
  // is the same findings with their evidence and confidences. Fetched via the authenticated
  // client rather than a plain link, since the artifact endpoint requires the bearer token.
  function downloadPdf() {
    api
      .get(`/results/${jobId}/raw/compliance_report_pdf`, { responseType: "blob" })
      .then(({ data }) => {
        const url = window.URL.createObjectURL(data);
        const link = document.createElement("a");
        link.href = url;
        link.download = `${jobId}_compliance_report.pdf`;
        link.click();
        window.URL.revokeObjectURL(url);
      })
      .catch(() => setReport((prev) => ({ ...prev, error: "PDF not available for this scan." })));
  }

  return (
    <div>
      <button type="button" className="tab" onClick={onBack} style={{ marginBottom: "14px" }}>
        ← Back to scans
      </button>

      <div className="layout scan-detail-layout">
        <section>
          <div style={{ display: "flex", alignItems: "center", gap: "10px", margin: "0 0 10px" }}>
            <h3 style={{ margin: 0, fontSize: "0.9rem" }}>Compliance Report</h3>
            {!report.loading && !report.error && (
              <>
                <button type="button" className="tab" onClick={downloadPdf}>
                  Download PDF
                </button>
                <EmailReportButton jobId={jobId} />
              </>
            )}
          </div>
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
      </div>
    </div>
  );
}

export default ScanDetail;
