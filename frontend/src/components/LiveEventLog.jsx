import { useEffect, useMemo, useRef, useState } from "react";

function fmtTime(value) {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleTimeString();
}

function LiveEventLog({ events }) {
  const listRef = useRef(null);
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
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    setAutoScroll(distanceFromBottom <= 28);
  }

  function resumeLive() {
    const el = listRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    setAutoScroll(true);
  }

  return (
    <section className="card">
      <h2>Live Event Log</h2>
      <div className="event-log-wrap" ref={listRef} onScroll={handleScroll}>
        {sorted.length === 0 ? (
          <p className="muted">No events yet. Start a job to stream backend activity.</p>
        ) : (
          sorted.map((evt) => (
            <div key={evt.seq} className={`event-item event-${evt.level || "info"}`}>
              <div className="event-meta">
                <span className="event-time">{fmtTime(evt.timestamp)}</span>
                <span className="event-level">{(evt.level || "info").toUpperCase()}</span>
                <span className="event-seq">#{evt.seq}</span>
              </div>
              <div className="event-message">{evt.message}</div>
              {evt.stage ? <div className="event-stage">Stage: {evt.stage}</div> : null}
            </div>
          ))
        )}
      </div>
      {!autoScroll && sorted.length > 0 ? (
        <div className="event-log-controls">
          <button type="button" className="button button-secondary" onClick={resumeLive}>
            Back To Live Events
          </button>
        </div>
      ) : null}
    </section>
  );
}

export default LiveEventLog;
