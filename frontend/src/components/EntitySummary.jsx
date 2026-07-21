function EntitySummary({ results }) {
  const semantic = results?.dxf_semantic || {};
  const cad      = results?.cad_model || {};

  const totalEntities = semantic.entity_count || cad.total_entities || 0;
  const types         = cad.global_type_counts || {};
  const maxCount      = Math.max(...Object.values(types), 1);

  return (
    <section className="card">
      <h2>Extraction Summary</h2>

      {totalEntities > 0 ? (
        <>
          <p className="kpi">{totalEntities.toLocaleString()}</p>
          <p className="kpi-sub">Total Entities Extracted</p>
        </>
      ) : null}

      <div className="summary-grid">
        {Object.keys(types).length ? (
          Object.entries(types).map(([type, count]) => (
            <div className="summary-item" key={type}>
              <div>
                <span style={{ fontSize: "1.4rem", fontWeight: 700, color: "var(--text)", letterSpacing: "-0.03em", fontVariantNumeric: "tabular-nums" }}>
                  {count.toLocaleString()}
                </span>
                <span style={{ fontSize: "0.69rem", color: "var(--muted)", textTransform: "capitalize" }}>{type}</span>
                <div
                  className="summary-bar"
                  style={{ width: `${Math.max(20, Math.round((count / maxCount) * 100))}%` }}
                />
              </div>
            </div>
          ))
        ) : (
          <p className="muted" style={{ gridColumn: "1 / -1", fontSize: "0.81rem", margin: 0 }}>
            Run processing to view entity breakdown.
          </p>
        )}
      </div>
    </section>
  );
}

export default EntitySummary;
