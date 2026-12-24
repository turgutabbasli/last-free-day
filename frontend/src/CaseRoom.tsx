import { useEffect, useRef, useState, type ReactNode } from "react";
import { call, longDate, money, type CaseView, type Fact } from "./api";
import { Conversation, type Act } from "./Conversation";
import { DayStrip } from "./DayStrip";
import { InvoiceSheet } from "./InvoiceSheet";
import { LabReport } from "./Lab";

const STATUS: Record<string, string> = {
  RECEIVED: "Reading the invoice", EXTRACTED: "Applying the rules", AUDITED: "Planning the evidence",
  GATHERING_EVIDENCE: "Gathering evidence", DECIDED: "Writing and checking the message",
  AWAITING_APPROVAL: "Needs your approval", SENT: "Message sent", WAITING_REPLY: "Waiting for the carrier",
  REPLY_REVIEW: "Checking the carrier's message", CLOSED: "Closed",
};
const KIND = { rule: "Rule", contract: "Contract", reasonableness: "Reasonableness" };

export function CaseRoom({ id, leave, open }: { id: string; leave: () => void; open: (id: string) => void }) {
  const [view, setView] = useState<CaseView | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let stream: EventSource | undefined;
    let gone = false;
    call<CaseView>(`/cases/${id}`).then((first) => {
      if (gone) return;
      setView(first);
      stream = new EventSource(`/api/cases/${id}/stream`);
      stream.onmessage = (e) => {
        const next: CaseView = JSON.parse(e.data);
        setView((old) => (old && old.seq > next.seq ? old : next));
      };
    }, (e: Error) => setError(e.message));
    return () => { gone = true; stream?.close(); };
  }, [id]);

  const act = async (path: string, body: unknown = {}) => {
    setError("");
    try {
      setView(await call<CaseView>(`/cases/${id}/${path}`, body));
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  };

  if (!view) {
    return (
      <main className="p-8">
        <p role={error ? "alert" : "status"}>{error || "Opening the case"}</p>
        {error && <button className="btn mt-4" onClick={leave}>Back to the start</button>}
      </main>
    );
  }
  return (
    <Room view={view} act={act} leave={leave}>
      {error && <p role="alert" className="mb-3 border-2 border-stamp bg-paper p-3 font-semibold text-stamp">{error}</p>}
      {view.fault && <LabReport view={view} fault={view.fault} open={open} />}
      {view.hold?.kind === "paused" && !view.fault && (
        <p className="mb-3">While the case is paused you can <button className="font-semibold underline underline-offset-4" onClick={() => open("recorded")}>watch a recorded run</button>.</p>
      )}
    </Room>
  );
}

/** For the keyboard: past the days and the sentences, straight to what waits for the visitor. */
function toNextStep() {
  const next = document.querySelector<HTMLElement>("[data-next]:not(:disabled)") ?? document.querySelector<HTMLElement>("[aria-label=Messages]");
  next?.focus();
}

/** The case room itself. A recorded run uses it too, without anything to press. */
export function Room({ view, act, leave, children }: { view: CaseView; act: Act | null; leave: () => void; children?: ReactNode }) {
  const [facts, setFacts] = useState<string[]>([]); // the facts behind whatever the visitor picked
  const picked = facts.map((f) => view.facts[f]).filter(Boolean);
  return (
    <div className="mx-auto max-w-[110rem] px-3 pb-10 sm:px-5">
      <button className="btn sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-20" onClick={toNextStep}>Go to the next step</button>
      <Header view={view} leave={leave} />
      {children}
      {/* In reading order, so that the Tab key follows what a phone shows. Wide screens place the parts by column. */}
      <main className="grid grid-cols-[minmax(0,1fr)] items-start gap-4 room:grid-cols-[minmax(16rem,22rem)_minmax(0,2fr)_minmax(20rem,26rem)] room:grid-rows-[auto_auto_auto_1fr]">
        <div className="min-w-0 room:col-start-2 room:row-start-1"><DayStrip view={view} /></div>
        <div className="min-w-0 room:col-start-3 room:row-span-4 room:row-start-1 room:self-stretch">
          <Conversation view={view} act={act} picked={facts} pick={setFacts} />
        </div>
        <div className="min-w-0 room:col-start-2 room:row-start-2"><Grounds view={view} pick={setFacts} /></div>
        <div className="min-w-0 room:col-start-2 room:row-start-3"><Log view={view} /></div>
        <div className="min-w-0 room:col-start-1 room:row-span-4 room:row-start-1"><InvoiceSheet view={view} facts={picked} recorded={!act} /></div>
      </main>
    </div>
  );
}

function Header({ view, leave }: { view: CaseView; leave: () => void }) {
  const a = view.amounts;
  const approved = view.status === "AWAITING_APPROVAL" && !view.approval; // a worker is about to send it
  const working = (approved || !["AWAITING_APPROVAL", "WAITING_REPLY", "CLOSED"].includes(view.status)) && !view.hold;
  const label = view.hold ? (view.hold.kind === "paused" ? "Paused" : "Needs a person") : approved ? "Approved, sending" : STATUS[view.status];
  return (
    <header className="sticky top-0 z-10 -mx-3 mb-4 border-b border-rule bg-desk px-3 py-3 sm:-mx-5 sm:px-5 max-room:static">
      <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-3">
        <div className="min-w-0">
          <button className="py-1 text-sm font-semibold underline underline-offset-4" onClick={leave}>Last Free Day</button>
          <h1 className="text-xl leading-tight font-semibold">{view.title}</h1>
          <p className="text-sm text-soft">{view.importer} against {view.carrier}, {longDate(view.today)}</p>
        </div>
        <dl className="flex flex-wrap items-end gap-x-6 gap-y-2" aria-live="polite">
          <Amount name="Billed" value={a?.billed} />
          <Amount name="Contested" value={a?.contested} strong />
          <Amount name="Accepted" value={a?.accepted} />
          {a && Number(a.open) > 0 && <Amount name="Not checked yet" value={a.open} />}
          <div className="max-w-56">
            <dt className="text-sm text-soft">Next deadline</dt>
            <dd className="font-semibold">{view.timer_text ?? "None running"}</dd>
          </div>
        </dl>
        <p role="status" className={`stamp text-base ${view.hold || view.approval ? "text-stamp" : ""}`}>
          {label}{working && <span aria-hidden="true" className="ml-1 inline-block motion-safe:animate-pulse">...</span>}
        </p>
      </div>
    </header>
  );
}

function Amount({ name, value, strong }: { name: string; value?: string; strong?: boolean }) {
  return (
    <div>
      <dt className="text-sm text-soft">{name}</dt>
      <dd className={`text-2xl leading-tight font-semibold ${strong ? "text-stamp" : ""}`}>{value === undefined ? "–" : money(value)}</dd>
    </div>
  );
}

function Grounds({ view, pick }: { view: CaseView; pick: (f: string[]) => void }) {
  if (!view.amounts) return null;
  const rows = view.grounds;
  return (
    <section className="sheet p-4" aria-labelledby="grounds">
      <h2 id="grounds" className="mb-1 text-lg font-semibold">
        {rows.length ? "Why it is contested" : view.status === "GATHERING_EVIDENCE" ? "No ground found yet" : "Nothing to contest: the charge is correct"}
      </h2>
      <ul>
        {rows.map((g) => (
          <li key={g.code} className="flex flex-wrap items-baseline justify-between gap-x-4 border-t border-rule py-2 first:border-t-0">
            <button className="min-w-0 flex-1 basis-64 text-left hover:underline" onClick={() => pick([`CALC.${g.code}`, ...g.cites.map((c) => `REG.${c}`)])}>
              <span className="font-semibold">{g.title}</span>
              <span className="block text-sm text-soft">
                {KIND[g.kind]}{g.cites.length > 0 && `, 46 CFR ${g.cites.join(", ")}`}
                {g.kind === "reasonableness" && ". An argument, not an automatic win."}
                {g.curable && ". The carrier may send a corrected invoice."}
              </span>
            </button>
            <span className="font-semibold text-stamp">{money(g.amount)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Log({ view }: { view: CaseView }) {
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => { list.current?.scrollTo({ top: list.current.scrollHeight }); }, [view.seq]);
  return (
    <section className="sheet p-4" aria-labelledby="log">
      <h2 id="log" className="mb-1 text-lg font-semibold">What the agent did</h2>
      <ol ref={list} tabIndex={0} aria-label="Event log" className="max-h-72 overflow-y-auto text-sm">
        {view.log.map((e) => (
          <li key={e.seq} className="flex gap-3 border-t border-rule py-1 first:border-t-0">
            <span className="w-7 shrink-0 text-right text-soft">{e.seq}</span>
            <span className="min-w-0 break-words">{e.text}</span>
          </li>
        ))}
      </ol>
      {view.offline && <p className="mt-2 text-sm text-soft">Made with an offline stand-in, not with an AI model.</p>}
    </section>
  );
}

export function FactList({ facts, retired }: { facts: Fact[]; retired: Record<string, string> }) {
  return (
    <ul className="mt-1 mb-2 border-l-4 border-ink bg-desk px-3 py-2 text-sm">
      {facts.map((f) => (
        <li key={f.id} className="py-1">
          {f.text}
          <span className="block text-soft">
            Source: {f.source.document}{f.source.page && `, page ${f.source.page}`}
            {retired[f.id] && `. Replaced later by ${retired[f.id]}`}
          </span>
        </li>
      ))}
    </ul>
  );
}
