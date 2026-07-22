import { useEffect, useMemo, useState } from "react";
import api from "../apiClient";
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

function JsonViewer({ jobId }) {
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

    api
      .get(`/results/${jobId}/tab/${activeTab}`)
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

  function handleDownload() {
    // Downloads must also carry the auth header, so route through the authenticated
    // client instead of a plain <a href> GET (which would 401 - no way to attach a
    // bearer token to a browser-navigated request).
    api.get(current.downloadUrl, { responseType: "blob" }).then(({ data }) => {
      const url = window.URL.createObjectURL(data);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${jobId}_${activeTab}.json`;
      link.click();
      window.URL.revokeObjectURL(url);
    });
  }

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
          <button type="button" className="tab" onClick={handleDownload}>
            Download {activeTab}.json
          </button>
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
