import { useEffect, useRef, useState } from "react";
import { useLanguage } from "../i18n/LanguageContext";

function defaultTitleFromFilename(filename) {
  if (!filename) return "";
  return filename.toLowerCase().endsWith(".dwg") ? filename.slice(0, -4) : filename;
}

function UploadCloudIcon() {
  return (
    <svg className="upload-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="16 16 12 12 8 16" />
      <line x1="12" y1="12" x2="12" y2="21" />
      <path d="M20.39 18.39A5 5 0 0 0 18 9h-1.26A8 8 0 1 0 3 16.3" />
    </svg>
  );
}

function FileIcon() {
  return (
    <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ flexShrink: 0 }}>
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <polyline points="14 2 14 8 20 8" />
    </svg>
  );
}

function SpinnerIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" style={{ animation: "spin 0.9s linear infinite", flexShrink: 0 }}>
      <path d="M21 12a9 9 0 1 1-6.219-8.56" />
    </svg>
  );
}

function FileUpload({ selectedFile, onFileSelected, onUpload, disabled, emailOnComplete, onEmailOnCompleteChange }) {
  const { t } = useLanguage();
  const inputRef = useRef(null);
  const [isDragActive, setIsDragActive] = useState(false);
  const [titleModalOpen, setTitleModalOpen] = useState(false);
  const [titleValue, setTitleValue] = useState("");

  useEffect(() => {
    if (selectedFile) setTitleValue(defaultTitleFromFilename(selectedFile.name));
  }, [selectedFile]);

  const chooseFile = () => { if (!disabled) inputRef.current?.click(); };

  const openTitleModal = () => {
    if (!selectedFile || disabled) return;
    setTitleModalOpen(true);
  };

  const confirmUpload = () => {
    setTitleModalOpen(false);
    onUpload((titleValue || "").trim() || defaultTitleFromFilename(selectedFile?.name));
  };

  const onDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragActive(false);
    if (disabled) return;
    const file = e.dataTransfer.files?.[0];
    if (file) onFileSelected(file);
  };

  const onDragOver = (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (!disabled) setIsDragActive(true);
  };

  const onDragLeave = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragActive(false);
  };

  return (
    <section className="card upload-card">
      <h2>{t("upload.title")}</h2>

      <div
        className={`dropzone${isDragActive ? " dropzone-active" : ""}${disabled ? " dropzone-disabled" : ""}`}
        onDrop={onDrop}
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onClick={chooseFile}
        role="button"
        tabIndex={disabled ? -1 : 0}
        onKeyDown={(e) => e.key === "Enter" && chooseFile()}
        aria-label={t("upload.dropAria")}
      >
        <UploadCloudIcon />
        <p className="dropzone-title">{isDragActive ? t("upload.releaseToIntake") : t("upload.dropHere")}</p>
        <small className="dropzone-subtitle">{t("upload.subtitle")}</small>
        <button
          type="button"
          className="button button-secondary"
          style={{ fontSize: "0.77rem", padding: "5px 14px" }}
          onClick={(e) => { e.stopPropagation(); chooseFile(); }}
          disabled={disabled}
        >
          {t("upload.browseFiles")}
        </button>
        <input
          ref={inputRef}
          type="file"
          accept=".dwg"
          className="hidden-input"
          onChange={(e) => onFileSelected(e.target.files?.[0] || null)}
          disabled={disabled}
        />
      </div>

      {/* Disabled for demo - "email me when ready" checkbox never actually triggers a server-side
          send (see EmailReportButton), so hiding it until real email delivery is wired up.
      <label className="email-on-complete-check">
        <input
          type="checkbox"
          checked={emailOnComplete}
          onChange={(e) => onEmailOnCompleteChange(e.target.checked)}
          disabled={disabled}
        />
        <span>Email me the compliance report when it's ready</span>
      </label>
      */}

      <div className="upload-footer">
        <span className="file-chip">
          {selectedFile ? <><FileIcon />{selectedFile.name}</> : <span style={{ color: "var(--muted-2)", fontStyle: "italic" }}>{t("upload.noFileSelected")}</span>}
        </span>
        <button
          type="button"
          className="button"
          onClick={openTitleModal}
          disabled={!selectedFile || disabled}
          style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}
        >
          {disabled ? <><SpinnerIcon />{t("upload.processing")}</> : t("upload.launchPipeline")}
        </button>
      </div>

      {titleModalOpen && (
        <div className="modal-backdrop" onClick={() => setTitleModalOpen(false)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <h3 className="modal-title">{t("upload.nameThisRun")}</h3>
            <p className="muted" style={{ fontSize: "0.78rem", margin: "0 0 12px" }}>
              {t("upload.renameHint")}
            </p>
            <input
              type="text"
              className="modal-input"
              value={titleValue}
              onChange={(e) => setTitleValue(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && confirmUpload()}
              autoFocus
              placeholder={t("upload.runTitlePlaceholder")}
            />
            <div className="modal-actions">
              <button type="button" className="tab" onClick={() => setTitleModalOpen(false)}>{t("common.cancel")}</button>
              <button type="button" className="button" onClick={confirmUpload} disabled={!titleValue.trim()}>
                {t("upload.launchPipeline")}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

export default FileUpload;
