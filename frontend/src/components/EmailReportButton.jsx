import { useEffect, useState } from "react";
import api from "../apiClient";
import { useLanguage } from "../i18n/LanguageContext";

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

// Browsers can't attach a file to a mailto: link, so "email the report" is
// implemented honestly as: download the PDF, then open the user's mail app
// with the recipient/subject/body pre-filled and a reminder to attach the
// file that just downloaded - not a silent server-side send.
function EmailReportButton({ jobId, filenameHint, autoOpen, onAutoOpenHandled, label }) {
  const { t } = useLanguage();
  const displayLabel = label || t("emailReport.label");
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (autoOpen) {
      setOpen(true);
      onAutoOpenHandled?.();
    }
  }, [autoOpen, onAutoOpenHandled]);

  function close() {
    if (sending) return;
    setOpen(false);
    setEmail("");
    setError("");
  }

  async function handleSend() {
    const trimmed = email.trim();
    if (!EMAIL_RE.test(trimmed)) {
      setError(t("emailReport.invalidEmail"));
      return;
    }
    setSending(true);
    setError("");
    try {
      const { data } = await api.get(`/results/${jobId}/raw/compliance_report_pdf`, { responseType: "blob" });
      const downloadName = `${filenameHint || jobId}_compliance_report.pdf`;
      const url = window.URL.createObjectURL(data);
      const link = document.createElement("a");
      link.href = url;
      link.download = downloadName;
      link.click();
      window.URL.revokeObjectURL(url);

      const subject = encodeURIComponent(t("emailReport.mailSubject", { name: filenameHint || jobId }));
      const body = encodeURIComponent(t("emailReport.mailBody", { filename: downloadName }));
      window.location.href = `mailto:${trimmed}?subject=${subject}&body=${body}`;
      close();
    } catch (err) {
      setError(err?.response?.data?.detail || t("emailReport.prepareFailed"));
    } finally {
      setSending(false);
    }
  }

  return (
    <>
      <button type="button" className="tab" onClick={() => setOpen(true)}>
        {displayLabel}
      </button>
      {open && (
        <div className="modal-backdrop" onClick={close}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
            <h3 className="modal-title">{t("emailReport.modalTitle")}</h3>
            <p className="muted" style={{ fontSize: "0.79rem", margin: "0 0 14px" }}>
              {t("emailReport.modalDesc")}
            </p>
            <input
              type="email"
              className="modal-input"
              placeholder={t("emailReport.placeholder")}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleSend()}
              autoFocus
              disabled={sending}
            />
            {error && <p className="modal-error">{error}</p>}
            <div className="modal-actions">
              <button type="button" className="button button-secondary" onClick={close} disabled={sending}>
                {t("common.cancel")}
              </button>
              <button type="button" className="button" onClick={handleSend} disabled={sending}>
                {sending ? t("emailReport.preparing") : t("common.send")}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

export default EmailReportButton;
