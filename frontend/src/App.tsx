import { useCallback, useEffect, useRef, useState } from "react";
import { type CallRecord, type CallRow, fetchCall, fetchCalls, fetchTicket, type Ticket } from "./api";
import { Call, type Failure } from "./Call";
import { Decision, Transcript } from "./Record";
import { Stages } from "./Stages";
import { failureText, rowLabel } from "./view";

const POLL_MS = 1000;
// The last writes of a call land just after it ends.
const SETTLE_MS = 1500;

export function App() {
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [calling, setCalling] = useState(false);
  const [failure, setFailure] = useState("");
  const [serverDown, setServerDown] = useState("");
  const [rows, setRows] = useState<CallRow[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [record, setRecord] = useState<CallRecord | null>(null);
  const busy = useRef(false);
  const live = ticket !== null;

  const refresh = useCallback(async () => {
    try {
      setRows(await fetchCalls());
      setServerDown("");
    } catch (error) {
      setServerDown(failureText(error as Error));
    }
  }, []);

  // The list, at the start and around each call.
  useEffect(() => {
    void refresh();
    const timer = setTimeout(() => void refresh(), SETTLE_MS);
    return () => clearTimeout(timer);
  }, [refresh, live]);

  // The record: every second during a call, otherwise once, and once more when it has settled.
  useEffect(() => {
    if (!selected) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const load = async (again: boolean) => {
      try {
        const found = await fetchCall(selected);
        if (stopped) return;
        setRecord(found);
        setServerDown("");
      } catch (error) {
        if (stopped) return;
        setServerDown(failureText(error as Error));
      }
      if (live) timer = setTimeout(() => void load(true), POLL_MS);
      else if (again) timer = setTimeout(() => void load(false), SETTLE_MS);
    };
    void load(true);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [selected, live]);

  const hangUp = useCallback(() => setTicket(null), []);
  const fail = useCallback((found: Failure) => {
    setFailure(failureText(found));
    setTicket(null);
  }, []);

  const start = async () => {
    if (busy.current) return;
    busy.current = true;
    setCalling(true);
    setFailure("");
    try {
      const found = await fetchTicket();
      setRecord(null);
      setSelected(found.call_id);
      setTicket(found);
    } catch (error) {
      fail(error as Error);
    } finally {
      busy.current = false;
      setCalling(false);
    }
  };

  const select = (callId: string) => {
    setFailure("");
    if (callId !== selected) setRecord(null);
    setSelected(callId);
  };

  const shown = record?.call_id === selected ? record : null;
  const listed = live && !rows.some((row) => row.call_id === ticket.call_id);

  return (
    <main>
      <nav aria-label="Calls">
        <h2>Calls</h2>
        <ul>
          {listed && <li className="this-call selected">This call</li>}
          {rows.map((row) => (
            <li key={row.call_id}>
              <button
                type="button"
                disabled={live}
                className={row.call_id === selected ? "selected" : ""}
                onClick={() => select(row.call_id)}
              >
                <span>{row.call_id === ticket?.call_id ? "This call" : rowLabel(row)}</span>
                <small>{row.call_id.slice(0, 13)}</small>
              </button>
            </li>
          ))}
        </ul>
      </nav>

      <section aria-label="Call">
        <h1>Lakeshore Davies LLP</h1>
        {(failure || serverDown) && (
          <p className="failure" role="alert">
            {[...new Set([failure, serverDown])].filter(Boolean).join(" ")}
          </p>
        )}
        {ticket ? (
          <Call key={ticket.call_id} ticket={ticket} onHangUp={hangUp} onFailure={fail} />
        ) : (
          <div className="buttons">
            <button type="button" className="call" disabled={calling} onClick={start}>
              Call
            </button>
          </div>
        )}
        {shown && <Stages call={shown} />}
        {shown && <Transcript call={shown} />}
      </section>

      <aside aria-label="Decision and why">
        <h2>
          Decision and why <em>Firm only</em>
        </h2>
        {shown ? <Decision call={shown} live={live} /> : <p className="empty">No call selected.</p>}
      </aside>
    </main>
  );
}
