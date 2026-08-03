import { useEffect, useState } from "react";
import api from "../apiClient";
// Email feature disabled for demo - see EmailReportButton.jsx
// import EmailReportButton from "./EmailReportButton";

function ScanDetail({ jobId, onBack }) {
  const [report, setReport] = useState({ loading: true, error: null, pdfUrl: null });

  useEffect(() => {
    let cancelled = false;
    let objectUrl = null;
    setReport({ loading: true, error: null, pdfUrl: null });

    api
      .get(`/results/${jobId}/raw/compliance_report_pdf`, { responseType: "blob" })
      .then(({ data }) => {
        if (cancelled) return;
        objectUrl = window.URL.createObjectURL(data);
        setReport({ loading: false, error: null, pdfUrl: objectUrl });
      })
      .catch((err) => {
        if (!cancelled) {
          setReport({ loading: false, error: err?.response?.data?.detail || "Compliance report not available for this scan.", pdfUrl: null });
        }
      });

    return () => {
      cancelled = true;
      if (objectUrl) window.URL.revokeObjectURL(objectUrl);
    };
  }, [jobId]);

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
                {/* Email feature disabled for demo - see EmailReportButton.jsx
                <EmailReportButton jobId={jobId} />
                */}
              </>
            )}
          </div>
          {report.loading ? (
            <p className="muted" style={{ fontSize: "0.82rem" }}>Loading compliance report...</p>
          ) : report.error ? (
            <p className="muted" style={{ fontSize: "0.82rem" }}>{report.error}</p>
          ) : (
            <div className="plan-review-frame">
              <iframe title="Compliance Report PDF" src={report.pdfUrl} className="pdf-frame" />
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

export default ScanDetail;
