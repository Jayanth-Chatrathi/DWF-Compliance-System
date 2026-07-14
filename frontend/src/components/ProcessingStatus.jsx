const STAGES = [
  "Uploading",
  "Converting DWF -> DXF",
  "Extracting CAD entities",
  "Building model",
  "Complete",
];

const STAGE_ALIASES = {
  "Running full extraction pipeline": "Extracting CAD entities",
  "Aggregating extracted JSON outputs": "Building model",
};

function ProcessingStatus({ statusData, eta }) {
  const rawStage = statusData?.stage || "Uploading";
  const currentStage = STAGE_ALIASES[rawStage] || rawStage;
  const progress = statusData?.progress ?? 0;
  const shouldShowEta = statusData?.status === "processing";
  const confidenceScore = Math.round((eta?.confidence?.score || 0) * 100);

  return (
    <section className="card">
      <h2>Processing Status</h2>
      <div className="progress-row">
        <span className="status-pill">{statusData?.status || "idle"}</span>
        <span>{progress}%</span>
      </div>
      <div className="progress-bar">
        <div className="progress-fill" style={{ width: `${progress}%` }} />
      </div>
      {shouldShowEta ? (
        <div className="eta-wrap">
          <p className="eta-line">Estimated time remaining: <strong>{eta?.text || "Calculating..."}</strong></p>
          <div className="eta-confidence-row">
            <span>ETA confidence</span>
            <strong>{eta?.confidence?.label || "Pending"}</strong>
          </div>
          <div className="eta-confidence-bar" role="progressbar" aria-label="ETA confidence" aria-valuemin={0} aria-valuemax={100} aria-valuenow={confidenceScore}>
            <div className="eta-confidence-fill" style={{ width: `${confidenceScore}%` }} />
          </div>
        </div>
      ) : null}
      <ul className="stage-list">
        {STAGES.map((stage) => {
          const reached = STAGES.indexOf(currentStage) >= STAGES.indexOf(stage) || progress === 100;
          const active = stage === currentStage && statusData?.status === "processing";
          return (
            <li key={stage} className={`${reached ? "stage-complete" : "stage-pending"} ${active ? "stage-active" : ""}`}>
              <span className="dot" />
              {stage}
            </li>
          );
        })}
      </ul>
      {statusData?.errors?.length ? (
        <div className="error-box">
          {statusData.errors.map((err) => (
            <p key={err}>{err}</p>
          ))}
        </div>
      ) : null}
    </section>
  );
}

export default ProcessingStatus;
