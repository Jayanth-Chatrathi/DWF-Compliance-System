function EntitySummary({ results }) {
  const semantic = results?.dxf_semantic || {};
  const cad = results?.cad_model || {};

  const totalEntities = semantic.entity_count || cad.total_entities || 0;
  const types = cad.global_type_counts || {};

  return (
    <section className="card">
      <h2>Extraction Summary</h2>
      <p className="kpi">Total entities: {totalEntities}</p>
      <div className="summary-grid">
        {Object.keys(types).length ? (
          Object.entries(types).map(([type, count], index) => (
            <div className="summary-item" key={type}>
              <div>
                <span>{type}</span>
                <div className="summary-bar" style={{ width: `${Math.min(100, 25 + index * 10)}%` }} />
              </div>
              <strong>{count}</strong>
            </div>
          ))
        ) : (
          <p className="muted">Run processing to view entity breakdown.</p>
        )}
      </div>
    </section>
  );
}

export default EntitySummary;
