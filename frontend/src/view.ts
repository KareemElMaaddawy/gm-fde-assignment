// What the page shows of a call. Pure: events in, text out. Nothing is decided here.

import type { CallEvent, CallRecord, CallRow } from "./api";

export type Line = {
  who: "Caller" | "Agent";
  text: string;
  cutOff: boolean;
  // Seconds from the end of the caller's speech to the first sound of the reply.
  latency: number | null;
};
export type Step = { id: number; title: string; details: string[] };
export type Trail = { current: string | null; visited: string[] };
export type Headline = { title: string; detail: string };
type Labels = Record<string, string>;
type Data = Record<string, unknown>;

// `tests/web/test_labels.py` compares these with `domain/model.py`.
const OUTCOMES: Labels = {
  connect: "Connect",
  book: "Book",
  redirect: "Redirect",
  handover: "Hand over",
};

const REASONS: Labels = {
  danger: "danger",
  asked_for_person: "asked for a person",
  conflict_held: "conflict held",
  name_unclear: "the caller's name was not clear",
  identity_failed: "says they are a client, could not be identified",
  other_incomplete: "the other side's name was incomplete twice",
  new_company: "a company that is not a client",
  not_legal_help: "not seeking legal help",
  not_handled: "not something the firm handles",
  not_checked: "no conflict check",
  matter_unclear: "which matter is not clear",
  need_unclear: "what they need is not clear",
  urgent: "urgent",
  urgent_nobody_free: "urgent, and nobody is free",
  urgent_later: "urgent, but asked for a later time",
  own_lawyer: "their own lawyer",
  colleague: "a colleague of their lawyer",
  requested_lawyer: "the lawyer they asked for",
  former_lawyer: "their former lawyer",
  suitable_lawyer: "a suitable lawyer",
  nobody_found: "nobody found",
  wants_other_lawyer: "wants someone other than their own lawyer",
  unsure: "the agent was unsure",
  blocked_reply: "a reply was blocked twice",
  silence: "the caller said nothing",
};

const RELATIONS: Labels = {
  new: "New caller or new problem",
  own_matter: "The client's own matter",
  past: "Past client",
  matter_unclear: "Which of their matters is not clear",
};

const CONFLICT_KINDS: Labels = {
  caller_is_adverse: "The caller is an adverse party",
  other_is_client: "The other side is a client",
  near_caller: "The caller is close to an adverse party's name",
  near_other: "The other side is close to a client's name",
  unreadable: "A name could not be read",
};

const DROPPED: Labels = {
  inactive: "inactive",
  wrong_area: "wrong area",
  wrong_side: "wrong side",
  not_accepting: "not taking new clients",
};

const CALLERS: Labels = {
  new: "new",
  individual: "says they are a client",
  company: "says they call for a client",
  new_company: "a company that is not a client",
};

const MATCHES: Labels = {
  none: "not matched",
  ambiguous: "more than one client fits",
  name_unclear: "name not clear",
};

// In the order they are shown.
const STAGES: Labels = {
  greeting: "Greeting",
  identify_caller: "Caller",
  identify_matter: "Matter",
  emergency_resources: "Emergency",
  conflict_check: "Conflict check",
  refer_out: "Refer out",
  route: "Lawyer and time",
  wrap_up: "Wrap up",
  end: "Goodbye",
};

const FAILURES: Labels = {
  NotAllowedError:
    "The microphone is blocked. Allow it for this page in the browser, then call again.",
  NotFoundError: "No microphone was found. Connect one, then call again.",
  NotReadableError: "The microphone is in use by another program. Close it, then call again.",
  ConnectionError: "LiveKit is not answering. Is `livekit-server --dev` running?",
  ServerError: "The page's server is not answering. Is `python -m receptionist.web` running?",
  NobodyError: "Nobody is answering. Is the voice worker running?",
  LostError: "The call was cut off. Are `livekit-server --dev` and the voice worker running?",
};

/** The label, or the value itself: something new is shown, never dropped. */
const label = (labels: Labels, value: string): string =>
  Object.hasOwn(labels, value) ? (labels[value] ?? value) : value;

const object = (value: unknown): Data =>
  typeof value === "object" && value !== null ? (value as Data) : {};
const text = (value: unknown): string => (typeof value === "string" ? value : "");
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const texts = (value: unknown): string[] => list(value).map(text).filter(Boolean);
const joined = (...parts: string[]): string => parts.filter(Boolean).join(" · ");

export function transcript(call: CallRecord): Line[] {
  const lines: Line[] = [];
  let last: Line | undefined;
  for (const { kind, data } of call.events) {
    const found = object(data);
    if (kind === "said") {
      lines.push({ who: "Caller", text: text(found.text), cutOff: false, latency: null });
    } else if (kind === "spoken") {
      last = { who: "Agent", text: text(found.text), cutOff: false, latency: null };
      lines.push(last);
    } else if (kind === "played" && last) {
      last.cutOff = found.in_full === false;
      last.latency = typeof found.latency === "number" ? found.latency : null;
    }
  }
  return lines;
}

export function steps(call: CallRecord): Step[] {
  return call.events
    .filter(({ kind }) => !["said", "spoken", "played", "stage"].includes(kind))
    .map((event) => ({ id: event.id, ...step(event, call) }));
}

export const stages = (): string[] => Object.keys(STAGES);
export const stageLabel = (stage: string): string => label(STAGES, stage);

/** Where the call is, and every stage it has been in, in the order it first got there. */
export function stageTrail(call: CallRecord): Trail {
  const moves = call.events
    .filter(({ kind }) => kind === "stage")
    .map(({ data }) => object(data))
    .filter(({ to }) => text(to));
  // In text nothing records the greeting, but the first move leaves it.
  const passed = moves.flatMap(({ from, to }) => [text(from), text(to)]).filter(Boolean);
  return { current: passed.at(-1) ?? null, visited: [...new Set(passed)] };
}

function step({ kind, data }: CallEvent, call: CallRecord): Omit<Step, "id"> {
  const found = object(data);
  switch (kind) {
    case "identified":
      return { title: `Caller: ${caller(found)}`, details: [] };
    case "conflict": {
      const why = text(found.kind);
      return {
        title: `Conflict check: ${text(found.gate)}`,
        details: why ? [label(CONFLICT_KINDS, why)] : [],
      };
    }
    case "decision":
      return decision(found, call);
    case "outcome":
      return { title: outcomeTitle(found.outcome, found.reason), details: [] };
    case "danger":
      return { title: "Danger reported", details: [] };
    default:
      return { title: kind, details: [] };
  }
}

function caller(found: Data): string {
  const match = text(found.match);
  if (match === "matched") return `client ${text(found.client_id)}`;
  const kind = text(found.kind);
  // A new caller has no match to fail.
  const newcomer = kind.startsWith("new") && match === "none";
  const who = label(CALLERS, kind);
  return newcomer ? who : [who, label(MATCHES, match)].filter(Boolean).join(", ");
}

function decision(found: Data, call: CallRecord): Omit<Step, "id"> {
  const details = [
    label(RELATIONS, text(found.relation)),
    label(REASONS, text(found.reason)),
  ].filter(Boolean);
  const ranked = texts(found.ranked).map((id) => label(call.lawyers, id));
  if (ranked.length) details.push(`Ranked ${ranked.length}: ${ranked.join(", ")}`);
  const dropped = droppedText(found.dropped);
  if (dropped) details.push(dropped);

  switch (found.outcome) {
    case "book":
      return { title: `Offered: ${times(found.slots)}`, details };
    case "connect":
      return { title: `Can connect: ${label(call.lawyers, text(found.lawyer_id))}`, details };
    default:
      return { title: label(OUTCOMES, text(found.outcome)), details };
  }
}

function droppedText(dropped: unknown): string {
  const reasons = Object.values(object(dropped)).map(text);
  const counts = new Map<string, number>();
  for (const reason of reasons) counts.set(reason, (counts.get(reason) ?? 0) + 1);
  const parts = [...counts]
    .sort(([, a], [, b]) => b - a)
    .map(([reason, count]) => `${count} ${label(DROPPED, reason)}`);
  return parts.length ? `Not suitable ${reasons.length}: ${parts.join(", ")}` : "";
}

/** Each day once: "Mon Nov 2, 1:00 PM · 1:30 PM". */
function times(slots: unknown): string {
  let before = "";
  const parts = list(slots).map((slot) => {
    const found = when(text(list(slot)[1]));
    const day = found.day === before ? "" : found.day;
    before = found.day;
    return [day, found.time].filter(Boolean).join(", ");
  });
  return joined(...parts);
}

/** Read and shown as UTC: times are Toronto's, and the browser must not move them. */
function when(iso: string): { day: string; time: string } {
  const date = new Date(`${iso}Z`);
  if (Number.isNaN(date.getTime())) return { day: "", time: iso };
  const show = (options: Intl.DateTimeFormatOptions) =>
    new Intl.DateTimeFormat("en-US", { ...options, timeZone: "UTC" })
      .format(date)
      .replace(/ /g, " ");
  const weekday = show({ weekday: "short" });
  return {
    day: `${weekday} ${show({ month: "short", day: "numeric" })}`,
    time: show({ hour: "numeric", minute: "2-digit" }),
  };
}

const outcomeTitle = (outcome: unknown, reason: unknown): string =>
  joined(label(OUTCOMES, text(outcome)), label(REASONS, text(reason)));

export function headline(call: CallRecord, live: boolean): Headline {
  const { outcome, handoff, lawyers } = call;
  if (!outcome) return { title: live ? "In progress" : "No outcome", detail: "" };
  const parts: string[] = [];
  if (outcome.lawyer_id) parts.push(label(lawyers, outcome.lawyer_id));
  if (outcome.start) {
    const { day, time } = when(outcome.start);
    parts.push(day, time);
  }
  const details = [parts.filter(Boolean).join(", ")];
  if (handoff && outcome.outcome !== "handover") {
    details.push(`Then handed over: ${label(REASONS, handoff)}`);
  }
  return { title: outcomeTitle(outcome.outcome, outcome.reason), detail: joined(...details) };
}

export function rowLabel(row: CallRow): string {
  return row.outcome ? outcomeTitle(row.outcome, row.reason) : "No outcome";
}

const STATES: Labels = { listening: "Listening", thinking: "Thinking", speaking: "Speaking" };

/** The agent is there only once it listens, thinks or speaks. */
export const answered = (state: string): boolean => Object.hasOwn(STATES, state);
export const stateLabel = (state: string): string =>
  answered(state) ? label(STATES, state) : "Connecting";

export function failureText(error: { name: string; message: string }): string {
  if (Object.hasOwn(FAILURES, error.name)) return label(FAILURES, error.name);
  return `The call did not work: ${error.message}`;
}

/** Ending a call makes its connection fail too, and that must not replace the real cause. */
export function firstOnly<T>(tell: (value: T) => void): {
  report: (value: T) => void;
  close: () => void;
} {
  let open = true;
  return {
    report: (value) => {
      if (!open) return;
      open = false;
      tell(value);
    },
    close: () => {
      open = false;
    },
  };
}
