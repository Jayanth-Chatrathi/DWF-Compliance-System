import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import ReactJson from "react-json-view";

const BASE_URL = "http://localhost:8000";

const TABS = [
  { key: "extracted_info", label: "All Extracted Info" },
  { key: "dxf_semantic", label: "DXF Semantic JSON" },
  { key: "cad_model", label: "CAD Model JSON" },
  { key: "processing_report", label: "Processing Report" },
];

// cad_model.json / dxf_semantic.json can be hundreds of MB to multiple GB on
// large drawings - rendering that much JSON in-browser will hang the tab, so
// warn and require an explicit click instead of auto-fetching.
const LARGE_FILE_WARN_BYTES = 20 * 1024 * 1024;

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
  const exp = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
  return `${(bytes / 1024 ** exp).toFixed(exp === 0 ? 0 : 1)} ${units[exp]}`;
}

// GET /results/{job_id} only returns lightweight summaries for these two -
// their full content (can be 1GB+) must be fetched on demand.
const RAW_FETCH_TABS = new Set(["dxf_semantic", "cad_model"]);

function JsonViewer({ results, jobId }) {
  const [activeTab, setActiveTab] = useState("extracted_info");
  const [query, setQuery] = useState("");
  const [rawCache, setRawCache] = useState({});
  const [loadingTab, setLoadingTab] = useState(null);
  const [loadError, setLoadError] = useState("");
  const [confirmedLarge, setConfirmedLarge] = useState({});

  const generatedFiles = results?.extracted_info?.generated_files || {};
  const sizeBytes = generatedFiles[activeTab]?.size_bytes ?? null;
  const isLarge = sizeBytes != null && sizeBytes > LARGE_FILE_WARN_BYTES;
  const needsFetch = RAW_FETCH_TABS.has(activeTab);
  const readyToFetch = needsFetch && (!isLarge || confirmedLarge[activeTab]) && rawCache[activeTab] === undefined;

  useEffect(() => {
    if (!readyToFetch || !jobId) return;
    let cancelled = false;
    setLoadingTab(activeTab);
    setLoadError("");
    axios
      .get(`${BASE_URL}/results/${jobId}/raw/${activeTab}`)
      .then(({ data }) => {
        if (!cancelled) setRawCache((prev) => ({ ...prev, [activeTab]: data }));
      })
      .catch((err) => {
        if (!cancelled) setLoadError(err?.response?.data?.detail || "Failed to load full JSON.");
      })
      .finally(() => {
        if (!cancelled) setLoadingTab(null);
      });
    return () => {
      cancelled = true;
    };
  }, [readyToFetch, activeTab, jobId]);

  const rawData = needsFetch ? rawCache[activeTab] || {} : results?.[activeTab] || {};
  const filteredData = useMemo(() => filterJson(rawData, query) || {}, [rawData, query]);

  const showLargeFileGate = needsFetch && isLarge && !confirmedLarge[activeTab];
  const showLoading = loadingTab === activeTab;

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
      <input
        className="search"
        type="text"
        placeholder="Search key or value"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <div className="json-wrap">
        {showLargeFileGate ? (
          <p className="muted" style={{ fontSize: "0.85rem" }}>
            This file is {formatBytes(sizeBytes)} — loading it in the browser may be slow or unresponsive.{" "}
            <button
              type="button"
              className="tab"
              onClick={() => setConfirmedLarge((prev) => ({ ...prev, [activeTab]: true }))}
            >
              Load anyway
            </button>
          </p>
        ) : showLoading ? (
          <p className="muted">Loading…</p>
        ) : loadError ? (
          <p className="muted">{loadError}</p>
        ) : (
          <ReactJson
            src={filteredData}
            name={false}
            collapsed={2}
            enableClipboard={false}
            displayObjectSize={true}
            displayDataTypes={false}
            theme="bright:inverted"
          />
        )}
      </div>
    </section>
  );
}

export default JsonViewer;
