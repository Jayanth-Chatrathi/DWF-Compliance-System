import { useEffect, useMemo, useRef, useState } from "react";
import { useLanguage } from "../i18n/LanguageContext";

function fmtTime(value) {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function LiveEventLog({ events }) {
  const { t } = useLanguage();
  const listRef    = useRef(null);
  const [autoScroll, setAutoScroll] = useState(true);

  const sorted = useMemo(() => {
    const arr = Array.isArray(events) ? [...events] : [];
    arr.sort((a, b) => (a.seq || 0) - (b.seq || 0));
    return arr;
  }, [events]);

  useEffect(() => {
    const el = listRef.current;
    if (!el || !autoScroll) return;
    el.scrollTop = el.scrollHeight;
  }, [sorted, autoScroll]);

  function handleScroll() {
    const el = listRef.current;
    if (!el) return;
    setAutoScroll(el.scrollHeight - el.scrollTop - el.clientHeight <= 28);
  }

  function resumeLive() {
    const el = listRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    setAutoScroll(true);
  }

  return (
    <section className="card">
      <h2>{t("eventLog.title")}</h2>
      <div className="event-log-wrap" ref={listRef} onScroll={handleScroll}>
        {sorted.length === 0 ? (
          <p className="muted" style={{ padding: "12px", margin: 0, fontSize: "0.78rem" }}>
            {t("eventLog.empty")}
          </p>
        ) : (
          sorted.map((evt) => (
            <div key={evt.seq} className={`event-item event-${evt.level || "info"}`}>
              <div className="event-meta">
                <span className="event-time">{fmtTime(evt.timestamp)}</span>
                <span className="event-level">{(evt.level || "info").toUpperCase()}</span>
                <span style={{ opacity: 0.5 }}>#{evt.seq}</span>
              </div>
              <div className="event-message">{evt.message}</div>
              {evt.stage ? <div className="event-stage">{t("eventLog.stagePrefix", { stage: evt.stage })}</div> : null}
            </div>
          ))
        )}
      </div>
      {!autoScroll && sorted.length > 0 && (
        <div className="event-log-controls">
          <button type="button" className="button button-secondary" style={{ fontSize: "0.76rem", padding: "5px 12px" }} onClick={resumeLive}>
            {t("eventLog.jumpToLive")}
          </button>
        </div>
      )}
    </section>
  );
}

export default LiveEventLog;
