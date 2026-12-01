import type { CallRecord } from "./api";
import { stageLabel, stages, stageTrail } from "./view";

export function Stages({ call }: { call: CallRecord }) {
  const { current, visited } = stageTrail(call);
  // A call from before there were stages has none to show.
  if (!current) return null;
  return (
    <ol className="stages" aria-label="Stages of the call">
      {stages().map((stage) => (
        <li
          key={stage}
          className={stage === current ? "current" : visited.includes(stage) ? "visited" : ""}
          aria-current={stage === current ? "step" : undefined}
        >
          {stageLabel(stage)}
        </li>
      ))}
    </ol>
  );
}
