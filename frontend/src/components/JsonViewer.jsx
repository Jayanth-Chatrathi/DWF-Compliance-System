import { useMemo, useState } from "react";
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

function JsonViewer({ results }) {
  const [activeTab, setActiveTab] = useState("extracted_info");
  const [query, setQuery] = useState("");

  const rawData = results?.[activeTab] || {};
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
    </section>
  );
}

export default JsonViewer;
