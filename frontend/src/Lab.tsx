import { useState } from "react";
import { call, type CaseView, type Fault } from "./api";

const FAULTS: Record<Fault, { name: string; breaks: string; todo: string; proves: string }> = {
  crash: {
    name: "Crash the worker",
    breaks: "The process dies after it sends a message and before it records it.",
    todo: "Approve the first message. The worker process will be killed right after it sends it.",
    proves: "A new worker process took the case over. The mail system refused the second copy, so the carrier got one message.",
  },
  rate_limit: {
    name: "Rate limit the model",
    breaks: "The provider answers HTTP 429 to every call.",
    todo: "The limit strikes when the agent starts to gather evidence.",
    proves: "The agent waited, tried the other model, then paused. After the pause it went on where it had stopped.",
  },
  bad_output: {
    name: "Break the model's answer",
    breaks: "The draft arrives with its second half missing.",
    todo: "The broken answer comes when the agent writes its message.",
    proves: "Neither answer passed validation. After one repair attempt the case went to a person and nothing was sent.",
  },
  source_down: {
    name: "Take an evidence source down",
    breaks: "The record of terminal closures answers HTTP 503.",
    todo: "The source fails when the agent asks for the terminal closures.",
    proves: "The agent went on without the closures and contests less. What it could not check is shown as not checked.",
  },
};
const KINDS = Object.keys(FAULTS) as Fault[];

export function FaultButtons({ busy, start, except }: { busy: boolean; start: (f: Fault) => void; except?: Fault }) {
  return (
    <ul className="grid gap-2 sm:grid-cols-2 room:grid-cols-4">
      {KINDS.filter((k) => k !== except).map((k) => (
        <li key={k}>
          <button className="btn h-full w-full" disabled={busy} onClick={() => start(k)}>
            {FAULTS[k].name}<span className="block text-sm font-normal">{FAULTS[k].breaks}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

/** What was broken in this case, and the log lines that show what the system did about it. */
export function LabReport({ view, fault, open }: { view: CaseView; fault: NonNullable<CaseView["fault"]>; open: (id: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const lines = view.log.filter((e) => e.trouble);
  const moved = lines.length > 0 && view.seq > lines[lines.length - 1].seq;
  const done = fault.over && (fault.kind === "bad_output" ? view.log.some((e) => e.type === "hold_set") : fault.kind === "crash" ? lines.some((e) => e.type === "message_sent") : moved && !view.hold);
  const start = async (kind: Fault) => {
    setBusy(true);
    try {
      open((await call<{ id: string }>("/cases", { scenario: "demo-1", fault: kind })).id);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };
  return (
    <section className="mb-4 border-2 border-ink bg-paper p-4" aria-labelledby="lab">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 id="lab" className="text-lg font-semibold">Failure lab: {FAULTS[fault.kind].name.toLowerCase()}</h2>
        <span role="status" className={`stamp ${done ? "" : "text-stamp"}`}>{done ? "Handled" : fault.fired ? "Failing now" : "Fault is set"}</span>
      </div>
      <p className="mt-1 max-w-4xl">{done ? FAULTS[fault.kind].proves : fault.fired ? FAULTS[fault.kind].breaks : FAULTS[fault.kind].todo}</p>
      <h3 className="mt-3 text-sm font-semibold">Lines from the event log</h3>
      <ol tabIndex={0} aria-label="Log lines about the failure" className="max-h-56 overflow-y-auto text-sm">
        {lines.map((e) => (
          <li key={e.seq} className="flex gap-3 border-t border-rule py-1 first:border-t-0">
            <span className="w-7 shrink-0 text-right text-soft">{e.seq}</span>
            <time className="shrink-0 text-soft" dateTime={e.at}>{new Date(e.at).toLocaleTimeString("en-GB")}</time>
            <span className="min-w-0 break-words">{e.text}</span>
          </li>
        ))}
      </ol>
      <details className="mt-3">
        <summary className="cursor-pointer font-semibold">Break something else</summary>
        <div className="mt-2"><FaultButtons busy={busy} start={start} except={fault.kind} /></div>
      </details>
      {error && <p role="alert" className="mt-2 font-semibold text-stamp">{error}</p>}
    </section>
  );
}
