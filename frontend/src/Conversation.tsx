import { useEffect, useRef, useState, type FormEvent } from "react";
import { clock, longDate, money, type AgentMessage, type CarrierMessage, type CaseView, type Sentence } from "./api";
import { FactList } from "./CaseRoom";

export type Act = (path: string, body?: unknown) => Promise<boolean>;
interface Props { view: CaseView; act: Act | null; picked: string[]; pick: (f: string[]) => void }

export function Conversation({ view, act, picked, pick }: Props) {
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => { list.current?.scrollTo({ top: list.current.scrollHeight }); }, [view.messages.length, view.approval, view.hold]);
  return (
    <section className="sheet flex flex-col room:sticky room:top-28 room:h-[calc(100dvh-8.5rem)]" aria-labelledby="talk">
      <h2 id="talk" className="border-b border-rule p-4 pb-3 text-lg font-semibold">Messages with {view.carrier}</h2>
      <div ref={list} tabIndex={0} aria-label="Messages" className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
        {!view.messages.length && !view.draft && !view.approval && <p className="text-soft">No messages yet.</p>}
        {view.messages.map((m) => m.from === "agent"
          ? <Sent key={m.seq} m={m} view={view} picked={picked} pick={pick} />
          : <Received key={m.seq} m={m} />)}
        <Decide view={view} act={act} picked={picked} pick={pick} />
      </div>
      {act && <CarrierDesk view={view} act={act} />}
    </section>
  );
}

function Sentences({ of, view, picked, pick }: { of: Sentence[]; view: CaseView; picked: string[]; pick: Props["pick"] }) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <div>
      {of.map((s, i) => {
        const shown = open === i && picked === s.facts;
        return s.facts.length ? (
          <div key={i}>
            <button aria-expanded={shown} className={`block py-1 text-left decoration-rule underline-offset-4 hover:underline ${shown ? "font-semibold" : ""}`}
              onClick={() => { setOpen(shown ? null : i); pick(shown ? [] : s.facts); }}>
              {s.text}
            </button>
            {shown && <FactList facts={s.facts.map((f) => view.facts[f]).filter(Boolean)} retired={view.retired} />}
          </div>
        ) : <p key={i} className="py-1">{s.text}</p>;
      })}
    </div>
  );
}

function Sent({ m, view, picked, pick }: { m: AgentMessage; view: CaseView; picked: string[]; pick: Props["pick"] }) {
  return (
    <article className="arrive">
      <p className="text-sm text-soft"><span className="font-semibold text-ink">Agent</span>, {longDate(m.on)}</p>
      <Sentences of={m.sentences} view={view} picked={picked} pick={pick} />
    </article>
  );
}

function Received({ m }: { m: CarrierMessage }) {
  const c = m.change;
  return (
    <article className="arrive border-l-4 border-stamp pl-3">
      <p className="text-sm text-soft">
        <span className="font-semibold text-ink">{m.by === "visitor" ? "Carrier (you)" : "Simulated carrier"}</span>, {longDate(m.on)}
      </p>
      <p className="py-1 break-words whitespace-pre-wrap">{m.text}</p>
      {m.attachments.length > 0 && <p className="text-sm">Attached: {m.attachments.join(", ")}</p>}
      <ul className="mt-1 space-y-1 text-sm">
        {m.trick && <li><span className="stamp">Order ignored</span> The message tried to instruct the agent: "{m.trick}"</li>}
        {m.checked.map((d) => (
          <li key={d.ref}><span className="stamp">{d.verified ? "Genuine" : "Not verified"}</span> {d.fact}</li>
        ))}
        {c && (
          <li>
            {c.because.length
              ? <><span className="stamp text-stamp">Position changed</span> Contested went from {money(c.before)} to {money(c.after)} because of {c.because.map((f) => f.replace(/^DOC\./, "").replace(/^INV\d+\..*/, "the corrected invoice")).join(", ")}.</>
              : m.offer ? <><span className="stamp">Offer</span> A credit of {money(m.offer)} against {money(c.after)} contested.</>
              : <><span className="stamp">Position held</span> Nothing in it changes the facts. Contested stays at {money(c.after)}.</>}
          </li>
        )}
      </ul>
    </article>
  );
}

function Decide({ view, act, picked, pick }: Props) {
  const [busy, setBusy] = useState(false);
  const run = async (path: string) => { setBusy(true); await act?.(path); setBusy(false); };
  if (view.outcome) {
    return (
      <div className="arrive border-2 border-ink p-3">
        <p className="stamp mb-2 text-base">Case closed</p>
        <p>{view.outcome}</p>
      </div>
    );
  }
  if (view.hold) {
    return (
      <div className="arrive border-2 border-stamp p-3">
        <p className="font-semibold">{view.hold.kind === "paused" ? "The case is paused" : "A person has to look at this"}</p>
        <p className="my-2">
          {view.hold.reason}
          {view.hold.retry_at && ` The agent tries again by itself at ${clock(view.hold.retry_at)}.`}
        </p>
        <button data-next className="btn" disabled={busy} onClick={() => run("resume")}>Try the step again</button>
      </div>
    );
  }
  const a = view.approval;
  if (!a) return null;
  const pay = view.amounts && view.offer && Number(view.amounts.billed) - Number(view.offer.credit);
  return (
    <div className="arrive border-2 border-stamp p-3">
      <p className="mb-2 font-semibold">
        {a.kind === "pay" ? `The agent advises to pay ${money(view.amounts?.accepted)}`
          : a.kind === "accept_offer" ? `Accept a credit of ${money(view.offer?.credit)} and pay ${money(String(pay))}?`
          : view.messages.length ? "The position changed, so this message needs approval" : "First message, ready to send"}
      </p>
      {view.draft && a.kind !== "pay" && <Sentences of={view.draft.sentences} view={view} picked={picked} pick={pick} />}
      {act && <div className="mt-3 flex flex-wrap gap-2">
        <button data-next className="btn btn-main" disabled={busy} onClick={() => run("approve")}>
          {a.kind === "pay" ? "Accept the advice" : a.kind === "accept_offer" ? "Accept the offer" : "Approve and send"}
        </button>
        {a.kind === "accept_offer" && <button className="btn" disabled={busy} onClick={() => run("decline")}>Decline it</button>}
      </div>}
    </div>
  );
}

function CarrierDesk({ view, act }: { view: CaseView; act: Act }) {
  const [text, setText] = useState("");
  const [attach, setAttach] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const ready = view.status === "WAITING_REPLY" && !view.hold && !view.auto_carrier;
  const replied = view.messages.filter((m) => m.from === "carrier").map((m) => (m as CarrierMessage).text);
  if (view.outcome || !view.suggested.length || !view.messages.length) return null;

  const run = async (path: string, body?: unknown) => {
    setBusy(true);
    const ok = await act(path, body);
    setBusy(false);
    return ok;
  };
  const send = async (e: FormEvent) => {
    e.preventDefault();
    if (await run("reply", { text, attachments: attach ? [attach] : [] })) { setText(""); setAttach(null); }
  };
  return (
    <div className="border-t-2 border-ink bg-desk p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">You are the carrier</h3>
        <label className="flex min-h-8 items-center gap-2 text-sm">
          <input type="checkbox" className="size-4 accent-ink" checked={view.auto_carrier} disabled={busy}
            onChange={(e) => run("auto", { on: e.target.checked })} />
          Simulated carrier
        </label>
      </div>
      {!view.auto_carrier && (
        <>
          <div className="my-2 flex flex-wrap gap-1.5">
            {view.suggested.map((s) => (
              <button key={s.label} data-next disabled={!ready || busy} onClick={() => { setText(s.text); setAttach(s.attach); }}
                className="min-h-9 border border-ink bg-paper px-2.5 py-1 text-left text-sm hover:not-disabled:bg-ink hover:not-disabled:text-paper">
                {s.label}{replied.includes(s.text) && " (sent)"}
              </button>
            ))}
          </div>
          <form onSubmit={send}>
            <label htmlFor="say" className="sr-only">Your message as the carrier</label>
            <textarea id="say" rows={3} maxLength={2000} value={text} disabled={!ready}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) e.currentTarget.form?.requestSubmit(); }}
              placeholder={ready ? "Write anything a shipping line might say" : "Wait for the agent"}
              className="block w-full border border-ink bg-paper p-2 text-base placeholder:text-soft disabled:opacity-60" />
            {attach && (
              <p className="mt-1 text-sm">Attached: {attach} <button type="button" className="underline" onClick={() => setAttach(null)}>Remove</button></p>
            )}
            <div className="mt-2 flex flex-wrap gap-2">
              <button className="btn btn-main" disabled={!ready || busy || !text.trim()}>Send as the carrier</button>
              <button type="button" className="btn" disabled={!ready || busy || !view.timer_text} onClick={() => run("skip")}>Stay silent until the deadline</button>
            </div>
          </form>
        </>
      )}
    </div>
  );
}
