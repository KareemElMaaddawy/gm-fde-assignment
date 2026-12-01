import { describe, expect, test } from "vitest";
import type { CallRecord } from "./api";
import recorded from "./recorded.json";
import { answered, failureText, firstOnly, headline, rowLabel, stageLabel, stages, stageTrail, stateLabel, steps, transcript } from "./view";

// Recorded from the real agent with a scripted model, on an invented firm.
const calls = recorded as unknown as Record<
  "booking" | "interrupted" | "held" | "redirect" | "danger" | "progress" | "silence",
  CallRecord
>;

const titles = (call: CallRecord) => steps(call).map((step) => step.title);
const withEvents = (...events: [string, unknown][]): CallRecord => ({
  call_id: "x",
  outcome: null,
  handoff: null,
  events: events.map(([kind, data], i) => ({ id: i + 1, kind, data: data as Record<string, unknown> })),
  lawyers: { L001: "Rosalind Ferreira" },
});

describe("transcript", () => {
  test("a booking: both sides in order, with the latency", () => {
    expect(transcript(calls.booking)).toEqual([
      { who: "Caller", text: "I'm Quillon Xavierby, I need a will", cutOff: false, latency: null },
      {
        who: "Agent",
        text: "I have one o'clock today with Bruno Castellane. Does that work?",
        cutOff: false,
        latency: 2.1,
      },
      { who: "Caller", text: "Yes please", cutOff: false, latency: null },
      {
        who: "Agent",
        text: "You're booked with Bruno Castellane on Monday, November 2 at 1:00 PM.",
        cutOff: false,
        latency: 1.4,
      },
    ]);
  });

  test("an interrupted offer is marked on its own line and no other", () => {
    const agent = transcript(calls.interrupted).filter((line) => line.who === "Agent");
    expect(agent.map((line) => line.cutOff)).toEqual([true, false, false]);
    expect(agent.map((line) => line.latency)).toEqual([1.9, 1.2, 1.3]);
  });

  test("played belongs to the last spoken before it, even after the caller spoke", () => {
    const call = withEvents(
      ["spoken", { text: "one" }],
      ["said", { text: "wait" }],
      ["played", { in_full: false, latency: null }],
      ["spoken", { text: "two" }],
    );
    expect(transcript(call).map((line) => line.cutOff)).toEqual([true, false, false]);
  });

  test("a reply that never played shows neither mark", () => {
    const [line] = transcript(withEvents(["spoken", { text: "one" }]));
    expect(line).toMatchObject({ cutOff: false, latency: null });
  });

  test("played with nothing spoken before it is ignored", () => {
    expect(transcript(withEvents(["played", { in_full: false, latency: 1 }]))).toEqual([]);
  });

  test("a call in progress", () => {
    expect(transcript(calls.progress).map((line) => line.who)).toEqual(["Caller", "Agent"]);
  });
});

describe("steps", () => {
  test("a booking", () => {
    expect(titles(calls.booking)).toEqual([
      "Caller: new",
      "Conflict check: clear",
      "Offered: Mon Nov 2, 1:00 PM · 1:30 PM · 2:00 PM",
      "Book · a suitable lawyer",
    ]);
  });

  test("lawyers that were dropped are counted by reason", () => {
    const decision = steps(calls.booking)[2];
    expect(decision?.details).toContain("Ranked 2: Bruno Castellane, Ingrid Solberg");
    expect(decision?.details).toContain("Not suitable 6: 5 wrong area, 1 inactive");
  });

  test("several reasons, the most frequent first", () => {
    const dropped = { a: "inactive", b: "wrong_area", c: "wrong_area" };
    const [step] = steps(withEvents(["decision", { outcome: "handover", ranked: [], dropped }]));
    expect(step?.details).toContain("Not suitable 3: 2 wrong area, 1 inactive");
  });

  test("a held conflict shows its kind", () => {
    const step = steps(calls.held)[1];
    expect(step?.title).toBe("Conflict check: held");
    expect(step?.details).toEqual(["The other side is close to a client's name"]);
  });

  test("a redirect", () => {
    expect(titles(calls.redirect)).toEqual(["Redirect · not something the firm handles"]);
  });

  test("a danger", () => {
    expect(titles(calls.danger)).toEqual(["Danger reported", "Hand over · danger"]);
  });

  test("silence", () => {
    expect(titles(calls.silence)).toEqual(["Hand over · the caller said nothing"]);
  });

  test("a call in progress has no outcome step", () => {
    expect(titles(calls.progress)).toEqual(["Caller: new"]);
  });

  test("a matched client is shown by id", () => {
    const data = { kind: "individual", match: "matched", client_id: "C001" };
    expect(titles(withEvents(["identified", data]))).toEqual(["Caller: client C001"]);
  });

  test("a failed try says so", () => {
    const data = { kind: "individual", match: "none", client_id: null };
    expect(titles(withEvents(["identified", data]))).toEqual([
      "Caller: says they are a client, not matched",
    ]);
  });

  test("a connect option names the lawyer", () => {
    const data = { outcome: "connect", reason: "own_lawyer", lawyer_id: "L001", slots: [] };
    expect(titles(withEvents(["decision", data]))).toEqual(["Can connect: Rosalind Ferreira"]);
  });

  test("slots on two days each show their day", () => {
    const slots = [["L001", "2026-11-02T16:30:00"], ["L001", "2026-11-03T09:00:00"]];
    expect(titles(withEvents(["decision", { outcome: "book", slots }]))).toEqual([
      "Offered: Mon Nov 2, 4:30 PM · Tue Nov 3, 9:00 AM",
    ]);
  });

  test("an unknown kind is shown by name", () => {
    expect(titles(withEvents(["teleported", { where: "Mars" }]))).toEqual(["teleported"]);
  });

  test("an unknown value is shown as it is", () => {
    expect(titles(withEvents(["outcome", { outcome: "sung", reason: "why_not" }]))).toEqual([
      "sung · why_not",
    ]);
  });

  test.each(["identified", "conflict", "decision", "outcome", "said", "spoken", "played", "danger"])(
    "%s with nothing usable in it does not crash",
    (kind) => {
      for (const data of [{}, null, { slots: "x", dropped: 3, ranked: {}, lawyer_id: 7 }, { slots: [1, [null]] }]) {
        const call = withEvents([kind, data]);
        expect(() => [steps(call), transcript(call), headline(call, true)]).not.toThrow();
      }
    },
  );

  test("a name from Object.prototype is not a label", () => {
    expect(titles(withEvents(["constructor", {}]))).toEqual(["constructor"]);
    expect(titles(withEvents(["outcome", { outcome: "toString", reason: "valueOf" }]))).toEqual([
      "toString · valueOf",
    ]);
  });
});

describe("headline", () => {
  test("a booking has the lawyer and the time, as recorded and in no other time zone", () => {
    expect(headline(calls.booking, false)).toEqual({
      title: "Book · a suitable lawyer",
      detail: "Bruno Castellane, Mon Nov 2, 1:00 PM",
    });
  });

  test("a handover says why", () => {
    expect(headline(calls.held, false)).toEqual({ title: "Hand over · conflict held", detail: "" });
  });

  test("a handoff after another outcome is shown next to it", () => {
    const call = { ...calls.redirect, handoff: "asked_for_person" };
    expect(headline(call, false).detail).toBe("Then handed over: asked for a person");
  });

  test("a handover is not repeated as its own handoff", () => {
    expect(headline(calls.danger, false).detail).toBe("");
  });

  test("no outcome: in progress during a call, and none after it", () => {
    expect(headline(calls.progress, true).title).toBe("In progress");
    expect(headline(calls.progress, false).title).toBe("No outcome");
  });
});

describe("the list", () => {
  test("a row is its outcome and why", () => {
    expect(rowLabel({ call_id: "a", outcome: "book", reason: "own_lawyer" })).toBe(
      "Book · their own lawyer",
    );
    expect(rowLabel({ call_id: "a", outcome: null, reason: null })).toBe("No outcome");
  });
});

describe("the call", () => {
  test.each([
    ["listening", "Listening"],
    ["thinking", "Thinking"],
    ["speaking", "Speaking"],
    ["connecting", "Connecting"],
    ["initializing", "Connecting"],
    ["disconnected", "Connecting"],
    ["something new", "Connecting"],
  ])("%s is shown as %s", (state, label) => {
    expect(stateLabel(state)).toBe(label);
  });

  test("only an agent that listens, thinks or speaks has answered", () => {
    expect(["listening", "thinking", "speaking"].every(answered)).toBe(true);
    expect(["connecting", "initializing", "disconnected", "failed"].some(answered)).toBe(false);
  });

  test.each([
    ["NotAllowedError", "microphone"],
    ["NotFoundError", "No microphone"],
    ["NotReadableError", "in use"],
    ["ConnectionError", "livekit-server --dev"],
    ["ServerError", "receptionist.web"],
    ["NobodyError", "Is the voice worker running?"],
  ])("%s says what to do", (name, expected) => {
    expect(failureText({ name, message: "m" })).toContain(expected);
  });

  test("anything else says what it was", () => {
    expect(failureText({ name: "Odd", message: "it broke" })).toContain("it broke");
  });
});

describe("firstOnly", () => {
  test("the first failure wins: ending the call makes the connection fail as well", () => {
    const seen: string[] = [];
    const { report } = firstOnly((name: string) => seen.push(name));
    report("NotAllowedError");
    report("ConnectionError");
    expect(seen).toEqual(["NotAllowedError"]);
  });

  test("nothing is reported once the call is over", () => {
    const seen: string[] = [];
    const { report, close } = firstOnly((name: string) => seen.push(name));
    close();
    report("ConnectionError");
    expect(seen).toEqual([]);
  });
});

describe("stages", () => {
  const moves = (...path: [string | null, string][]) =>
    withEvents(...path.map(([from, to]): [string, unknown] => ["stage", { from, to }]));

  test("the last move is where the call is", () => {
    const call = moves([null, "greeting"], ["greeting", "identify_caller"]);
    expect(stageTrail(call)).toEqual({
      current: "identify_caller",
      visited: ["greeting", "identify_caller"],
    });
  });

  test("the greeting counts as visited in text, where only the move out of it is recorded", () => {
    expect(stageTrail(moves(["greeting", "identify_caller"])).visited).toContain("greeting");
  });

  test("a stage the call came back to is current, and listed once", () => {
    const call = moves(["route", "conflict_check"], ["conflict_check", "route"]);
    expect(stageTrail(call)).toEqual({ current: "route", visited: ["route", "conflict_check"] });
  });

  test("a call without moves has no stage", () => {
    expect(stageTrail(calls.progress)).toEqual({ current: null, visited: [] });
  });

  test("a move with nothing usable in it does not crash and moves nothing", () => {
    for (const data of [{}, null, { to: 3 }, { from: "route" }]) {
      expect(stageTrail(withEvents(["stage", data])).current).toBeNull();
    }
  });

  test("moves clutter neither the decision nor the transcript", () => {
    const call = moves([null, "greeting"], ["greeting", "identify_caller"]);
    expect(steps(call)).toEqual([]);
    expect(transcript(call)).toEqual([]);
  });

  test("there are nine, each with a label, and an unknown one is shown as it is", () => {
    expect(stages()).toHaveLength(9);
    for (const stage of stages()) expect(stageLabel(stage)).not.toBe(stage);
    expect(stageLabel("lobby")).toBe("lobby");
  });
});
