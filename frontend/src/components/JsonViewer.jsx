import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import ReactJson from "react-json-view";

const TABS = [
  { key: "extracted_info", label: "All Extracted Info" },
  { key: "dxf_semantic", label: "DXF Semantic JSON" },
  { key: "cad_model", label: "CAD Model JSON" },
  { key: "processing_report", label: "Processing Report" },
];

function filterJson(value, query) {
  if (!query) return value;
  const q = query.toLowerCase();

  if (value === null || value === undefined) return null;

  if (typeof value !== "object") {
    return String(value).toLowerCase().includes(q) ? value : null;
  }

  if (Array.isArray(value)) {
    const filtered = value
      .map((item) => filterJson(item, query))
      .filter((item) => item !== null);
    return filtered.length ? filtered : null;
  }

  const output = {};
  Object.entries(value).forEach(([key, val]) => {
    const keyMatch = key.toLowerCase().includes(q);
    const filteredVal = filterJson(val, query);
    if (keyMatch || filteredVal !== null) {
      output[key] = keyMatch ? val : filteredVal;
    }
  });

  return Object.keys(output).length ? output : null;
}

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

function JsonViewer({ jobId, baseUrl }) {
  const [activeTab, setActiveTab] = useState("processing_report");
  const [query, setQuery] = useState("");
  // Per-tab cache so switching tabs back and forth doesn't refetch. Each entry is either
  // { loading: true }, { error: string }, { tooLarge: true, sizeBytes, downloadUrl }, or
  // { data: object }.
  const [tabState, setTabState] = useState({});

  useEffect(() => {
    if (!jobId || !activeTab) return;
    if (tabState[activeTab]) return; // already loaded/loading

    setTabState((prev) => ({ ...prev, [activeTab]: { loading: true } }));

    axios
      .get(`${baseUrl}/results/${jobId}/tab/${activeTab}`)
      .then(({ data }) => {
        if (data && data.too_large) {
          setTabState((prev) => ({
            ...prev,
            [activeTab]: { tooLarge: true, sizeBytes: data.size_bytes, downloadUrl: data.download_url },
          }));
        } else {
          setTabState((prev) => ({ ...prev, [activeTab]: { data } }));
        }
      })
      .catch((err) => {
        setTabState((prev) => ({
          ...prev,
          [activeTab]: { error: err?.response?.data?.detail || "Failed to load this tab." },
        }));
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, activeTab]);

  const current = tabState[activeTab];
  const rawData = current?.data || {};
  const filteredData = useMemo(() => filterJson(rawData, query) || {}, [rawData, query]);

  return (
    <section className="card">
      <h2>JSON Viewer</h2>
      <div className="tabs">
        {TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            className={`tab ${tab.key === activeTab ? "tab-active" : ""}`}
            onClick={() => setActiveTab(tab.key)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {!jobId ? (
        <p className="muted" style={{ fontSize: "0.82rem" }}>Run processing to view extracted data.</p>
      ) : current?.loading ? (
        <p className="muted" style={{ fontSize: "0.82rem" }}>Loading {activeTab}...</p>
      ) : current?.error ? (
        <p className="muted" style={{ fontSize: "0.82rem" }}>{current.error}</p>
      ) : current?.tooLarge ? (
        <div className="json-too-large" style={{ padding: "1rem", fontSize: "0.85rem" }}>
          <p>This file is {formatBytes(current.sizeBytes)} — too large to preview inline.</p>
          <a href={`${baseUrl}${current.downloadUrl}`} download>
            Download {activeTab}.json
          </a>
        </div>
      ) : (
        <>
          <input
            className="search"
            type="text"
            placeholder="Search key or value"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <div className="json-wrap">
            <ReactJson
              src={filteredData}
              name={false}
              collapsed={2}
              enableClipboard={false}
              displayObjectSize={true}
              displayDataTypes={false}
              theme="bright:inverted"
            />
          </div>
        </>
      )}
    </section>
  );
}

export default JsonViewer;
