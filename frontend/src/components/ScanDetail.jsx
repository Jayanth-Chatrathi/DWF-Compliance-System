import { useEffect, useState } from "react";
import api from "../apiClient";
import FloorExplorer from "./FloorExplorer";
import { useLanguage } from "../i18n/LanguageContext";
// Email feature disabled for demo - see EmailReportButton.jsx
// import EmailReportButton from "./EmailReportButton";

function ScanDetail({ jobId, onBack }) {
  const { t } = useLanguage();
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
          setReport({ loading: false, error: err?.response?.data?.detail || t("scanDetail.notAvailable"), pdfUrl: null });
        }
      });

    return () => {
      cancelled = true;
      if (objectUrl) window.URL.revokeObjectURL(objectUrl);
    };
  }, [jobId, t]);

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
      .catch(() => setReport((prev) => ({ ...prev, error: t("scanDetail.pdfNotAvailable") })));
  }

  return (
    <div>
      <button type="button" className="tab" onClick={onBack} style={{ marginBottom: "14px" }}>
        {t("scanDetail.backToScans")}
      </button>

      <div className="layout scan-detail-layout">
        <section>
          <div style={{ display: "flex", alignItems: "center", gap: "10px", margin: "0 0 10px" }}>
            <h3 style={{ margin: 0, fontSize: "0.9rem" }}>{t("scanDetail.title")}</h3>
            {!report.loading && !report.error && (
              <>
                <button type="button" className="tab" onClick={downloadPdf}>
                  {t("scanDetail.downloadPdf")}
                </button>
                {/* Email feature disabled for demo - see EmailReportButton.jsx
                <EmailReportButton jobId={jobId} />
                */}
              </>
            )}
          </div>
          {report.loading ? (
            <p className="muted" style={{ fontSize: "0.82rem" }}>{t("scanDetail.loading")}</p>
          ) : report.error ? (
            <p className="muted" style={{ fontSize: "0.82rem" }}>{report.error}</p>
          ) : (
            <div className="plan-review-frame">
              <iframe title={t("scanDetail.pdfIframeTitle")} src={report.pdfUrl} className="pdf-frame" />
            </div>
          )}
        </section>
      </div>

      {/* The report states a verdict; this is where the storey behind a finding gets read.
          Independent of the PDF above - a run can have a floor breakdown without a report,
          and vice versa, so this renders on its own error/empty states. */}
      <div style={{ marginTop: "16px" }}>
        <FloorExplorer jobId={jobId} />
      </div>
    </div>
  );
}

export default ScanDetail;
