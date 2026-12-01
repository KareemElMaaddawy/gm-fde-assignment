export type CallRow = { call_id: string; outcome: string | null; reason: string | null };

export type CallOutcome = {
  outcome: string;
  reason: string;
  lawyer_id: string | null;
  start: string | null;
};

// What an event holds depends on its kind, and a newer server may know more kinds.
export type CallEvent = { id: number; kind: string; data: Record<string, unknown> };

export type CallRecord = {
  call_id: string;
  outcome: CallOutcome | null;
  handoff: string | null;
  events: CallEvent[];
  lawyers: Record<string, string>;
};

export type Ticket = { url: string; token: string; call_id: string };

/** The page's own server did not answer. `view.ts` says what to do about it. */
export class ServerError extends Error {
  override name = "ServerError";
}

async function get<T>(path: string): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { cache: "no-store", signal: AbortSignal.timeout(5000) });
    if (response.ok) return (await response.json()) as T;
  } catch (error) {
    throw new ServerError(String(error));
  }
  throw new ServerError(`${path}: ${response.status}`);
}

export const fetchTicket = () => get<Ticket>("/token");
export const fetchCalls = () => get<CallRow[]>("/api/calls");
export const fetchCall = (callId: string) =>
  get<CallRecord>(`/api/calls/${encodeURIComponent(callId)}`);
