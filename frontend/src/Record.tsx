import { useEffect, useRef } from "react";
import type { CallRecord } from "./api";
import { headline, steps, transcript } from "./view";

export function Transcript({ call }: { call: CallRecord }) {
  const lines = transcript(call);
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight });
  }, [lines.length]);
  return (
    <ol className="transcript" ref={list}>
      {lines.map((line, index) => (
        <li key={index} className={line.who.toLowerCase()}>
          <b>{line.who}</b>
          <span>{line.text}</span>
          {(line.cutOff || line.latency !== null) && (
            <small>
              {line.cutOff && <mark>cut off</mark>}
              {line.latency !== null && <span>{line.latency.toFixed(1)} s</span>}
            </small>
          )}
        </li>
      ))}
    </ol>
  );
}

export function Decision({ call, live }: { call: CallRecord; live: boolean }) {
  const { title, detail } = headline(call, live);
  return (
    <>
      <div className="headline">
        <strong>{title}</strong>
        {detail && <p>{detail}</p>}
      </div>
      <ol className="steps">
        {steps(call).map((step) => (
          <li key={step.id}>
            {step.title}
            {step.details.map((line) => (
              <small key={line}>{line}</small>
            ))}
          </li>
        ))}
      </ol>
    </>
  );
}
