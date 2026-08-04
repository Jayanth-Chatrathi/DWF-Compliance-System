import { useLanguage } from "../i18n/LanguageContext";

// Entity breakdown rendered as a drafting "schedule" — the same table
// convention as a real door/window schedule on a drawing sheet: an index
// column, a ruled header, and a quantity column, rather than a grid of
// glossy tiles.
function EntitySummary({ results }) {
  const { t } = useLanguage();
  const totalEntities = results?.entity_count || results?.total_entities || 0;
  const types         = results?.global_type_counts || {};
  const entries        = Object.entries(types).sort((a, b) => b[1] - a[1]);
  const maxCount        = Math.max(...Object.values(types), 1);

  return (
    <section className="card">
      <h2>{t("entitySummary.title")}</h2>

      {totalEntities > 0 ? (
        <>
          <p className="kpi">{totalEntities.toLocaleString()}</p>
          <p className="kpi-sub">{t("entitySummary.totalExtracted")}</p>
        </>
      ) : null}

      {entries.length ? (
        <div className="schedule-wrap">
          <table className="schedule">
            <thead>
              <tr>
                <th>{t("entitySummary.colNo")}</th>
                <th>{t("entitySummary.colType")}</th>
                <th>{t("entitySummary.colDistribution")}</th>
                <th style={{ textAlign: "end" }}>{t("entitySummary.colQty")}</th>
              </tr>
            </thead>
            <tbody>
              {entries.map(([type, count], i) => (
                <tr key={type}>
                  <td className="schedule-index">{String(i + 1).padStart(2, "0")}</td>
                  <td className="schedule-label">{type}</td>
                  <td className="schedule-bar-cell">
                    <div className="schedule-bar-track">
                      <div className="schedule-bar-fill" style={{ width: `${Math.max(8, Math.round((count / maxCount) * 100))}%` }} />
                    </div>
                  </td>
                  <td className="schedule-count">{count.toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="muted" style={{ fontSize: "0.81rem", margin: 0 }}>
          {t("entitySummary.empty")}
        </p>
      )}
    </section>
  );
}

export default EntitySummary;
