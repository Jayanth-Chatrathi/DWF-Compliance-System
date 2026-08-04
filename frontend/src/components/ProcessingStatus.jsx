import { useLanguage } from "../i18n/LanguageContext";
import { statusLabel } from "../i18n/format";

// Backend stage identifiers (matched verbatim against statusData.stage) —
// kept in English as internal keys, with STAGE_LABEL_KEYS below mapping
// each to a translation key for display.
const STAGES = [
  "Uploading",
  "Extracting CAD entities",
  "Building model",
  "Complete",
];

const STAGE_ALIASES = {
  "Running full extraction pipeline": "Extracting CAD entities",
  "Aggregating extracted JSON outputs": "Building model",
};

const STAGE_LABEL_KEYS = {
  "Uploading": "processing.stageUploading",
  "Extracting CAD entities": "processing.stageExtracting",
  "Building model": "processing.stageBuilding",
  "Complete": "processing.stageComplete",
};

function ProcessingStatus({ statusData, eta }) {
  const { t, lang } = useLanguage();
  const rawStage    = statusData?.stage || "Uploading";
  const currentStage = STAGE_ALIASES[rawStage] || rawStage;
  const progress    = statusData?.progress ?? 0;
  const shouldShowEta = statusData?.status === "processing";
  const confidenceScore = Math.round((eta?.confidence?.score || 0) * 100);
  const statusKey   = statusData?.status || "idle";

  return (
    <section className="card">
      <h2>{t("processing.title")}</h2>

      <div className="progress-header">
        <span className={`progress-pill pill-${statusKey}`}>{statusLabel(lang, statusKey)}</span>
        <span className="progress-pct">{progress}%</span>
      </div>

      <div className="progress-track" role="progressbar" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100} aria-label={t("processing.progressAria")}>
        <div className="progress-fill" style={{ width: `${progress}%` }} />
      </div>

      {shouldShowEta && (
        <div className="eta-box">
          <p className="eta-line">{t("eta.remainingLabel")} <strong>{eta?.text || t("eta.calculating")}</strong></p>
          <div className="eta-confidence-row">
            <span>{t("eta.confidenceLabel")}</span>
            <strong>{eta?.confidence?.label || t("eta.confidencePending")}</strong>
          </div>
          <div className="eta-confidence-bar" role="progressbar" aria-label={t("processing.etaAria")} aria-valuenow={confidenceScore} aria-valuemin={0} aria-valuemax={100}>
            <div className="eta-confidence-fill" style={{ width: `${confidenceScore}%` }} />
          </div>
        </div>
      )}

      <ul className="stage-list">
        {STAGES.map((stage) => {
          const stageIndex   = STAGES.indexOf(currentStage);
          const thisIndex    = STAGES.indexOf(stage);
          const isReached    = stageIndex >= thisIndex || progress === 100;
          const isActive     = stage === currentStage && statusData?.status === "processing";
          const isComplete   = isReached && !isActive;

          return (
            <li
              key={stage}
              className={`stage-item ${isComplete ? "stage-complete" : isActive ? "stage-active" : "stage-pending"}`}
            >
              <div className="stage-dot-wrap">
                <div className="dot" />
              </div>
              <span className="stage-text">{t(STAGE_LABEL_KEYS[stage])}</span>
            </li>
          );
        })}
      </ul>

      {statusData?.errors?.length ? (
        <div className="error-box">
          {statusData.errors.map((err) => <p key={err}>{err}</p>)}
        </div>
      ) : null}
    </section>
  );
}

export default ProcessingStatus;
