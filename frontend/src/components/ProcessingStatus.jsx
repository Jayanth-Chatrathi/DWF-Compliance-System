const STAGES = [
  "Uploading",
  "Converting DWF → DXF",
  "Extracting CAD entities",
  "Building model",
  "Complete",
];

const STAGE_ALIASES = {
  "Running full extraction pipeline": "Extracting CAD entities",
  "Aggregating extracted JSON outputs": "Building model",
};

function ProcessingStatus({ statusData, eta }) {
  const rawStage    = statusData?.stage || "Uploading";
  const currentStage = STAGE_ALIASES[rawStage] || rawStage;
  const progress    = statusData?.progress ?? 0;
  const shouldShowEta = statusData?.status === "processing";
  const confidenceScore = Math.round((eta?.confidence?.score || 0) * 100);
  const statusKey   = statusData?.status || "idle";

  return (
    <section className="card">
      <h2>Processing Status</h2>

      <div className="progress-header">
        <span className={`progress-pill pill-${statusKey}`}>{statusKey}</span>
        <span className="progress-pct">{progress}%</span>
      </div>

      <div className="progress-track" role="progressbar" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100} aria-label="Processing progress">
        <div className="progress-fill" style={{ width: `${progress}%` }} />
      </div>

      {shouldShowEta && (
        <div className="eta-box">
          <p className="eta-line">Estimated time remaining: <strong>{eta?.text || "Calculating..."}</strong></p>
          <div className="eta-confidence-row">
            <span>ETA confidence</span>
            <strong>{eta?.confidence?.label || "Pending"}</strong>
          </div>
          <div className="eta-confidence-bar" role="progressbar" aria-label="ETA confidence" aria-valuenow={confidenceScore} aria-valuemin={0} aria-valuemax={100}>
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
              <span className="stage-text">{stage}</span>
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
