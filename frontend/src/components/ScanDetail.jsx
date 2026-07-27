import { useEffect, useState } from "react";
import ReactJson from "react-json-view";
import api from "../apiClient";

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
      </div>
    </div>
  );
}

export default ScanDetail;
