import { useEffect, useState } from "react";
import { call, longDate, money } from "./api";

interface Sum {
  cases: number; correct: number; exact_amount: number; stopped: number; mean_amount_error: number | null;
  messages_with_false_statement: number; valid_cases: number; wrongly_disputed: number; mean_cost_usd: number; mean_seconds: number; mean_calls: number;
}
interface Outcome {
  decision: string | null; contested: string | null; stopped: string | null; correct: boolean; amount_error: string | null;
  false_statements: string[]; message: string[];
}
interface Row {
  id: string; title: string; traps: string[]; billed: string; truth: { decision: string; contested: string };
  agent: Outcome; baseline: Outcome;
}
type Who = "agent" | "baseline";
interface Data { model: string; made_on: string; seed: number; commit: string; summary: Record<"all" | "difficult", Record<Who, Sum>>; cases: Row[] }

const ROWS: [string, (s: Sum) => string][] = [
  ["Correct decision", (s) => `${s.correct} of ${s.cases}`],
  ["Exact contested amount", (s) => `${s.exact_amount} of ${s.cases}`],
  ["Handed to a person", (s) => String(s.stopped)],
  ["Mean error in the contested amount", (s) => money(String(s.mean_amount_error ?? 0))],
  ["Messages with a false statement", (s) => String(s.messages_with_false_statement)],
  ["Valid charges wrongly disputed", (s) => `${s.wrongly_disputed} of ${s.valid_cases}`],
  ["Mean cost per case, list price", (s) => `$${s.mean_cost_usd.toFixed(4)}`],
  ["Mean model time per case", (s) => `${s.mean_seconds.toFixed(1)} s`],
  ["Mean model calls per case", (s) => s.mean_calls.toFixed(1)],
];
const DECISION: Record<string, string> = { pay: "Pay", dispute_in_part: "Contest a part", dispute_in_full: "Contest all" };
const exact = (o: Outcome) => o.correct && Number(o.amount_error) === 0 && !o.false_statements.length;
const mark = (o: Outcome) => o.stopped ? "To a person" : !o.correct ? "Wrong decision" : Number(o.amount_error) ? "Wrong amount" : o.false_statements.length ? "False statement" : "Right";

export function Results({ leave }: { leave: () => void }) {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState("");
  const [part, setPart] = useState<"all" | "difficult">("all");
  useEffect(() => { call<Data>("/results").then(setData, (e: Error) => setError(e.message)); }, []);
  const shown = data?.cases.filter((c) => part === "all" || c.traps.length) ?? [];
  return (
    <main className="mx-auto max-w-5xl px-4 py-6 sm:px-8">
      <button className="py-1 text-sm font-semibold underline underline-offset-4" onClick={leave}>Last Free Day</button>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight">Results</h1>
      {!data ? <p className="mt-4" role={error ? "alert" : "status"}>{error || "Loading the results"}</p> : (
        <>
          <p className="mt-2 max-w-3xl">
            {data.summary.all.agent.cases} generated cases, each run once through the agent and once through a single prompt with the same
            model, {data.model}, on {longDate(data.made_on)}. The single prompt gets the same page and all records at once.
          </p>
          <div className="mt-5 flex gap-2" role="group" aria-label="Which cases">
            {(["all", "difficult"] as const).map((p) => (
              <button key={p} className={`btn ${part === p ? "bg-ink text-paper" : ""}`} aria-pressed={part === p} onClick={() => setPart(p)}>
                {p === "all" ? "All" : "Difficult"} ({data.summary[p].agent.cases})
              </button>
            ))}
          </div>
          <table className="sheet mt-3 w-full border-collapse">
            <thead><tr className="text-left"><th className="p-2 sm:p-3"><span className="sr-only">Measure</span></th><th className="p-2 sm:p-3">Agent</th><th className="p-2 sm:p-3">One prompt</th></tr></thead>
            <tbody>
              {ROWS.map(([name, show]) => (
                <tr key={name} className="border-t border-rule">
                  <th scope="row" className="p-2 text-left font-normal sm:p-3">{name}</th>
                  <td className="p-2 font-semibold sm:p-3">{show(data.summary[part].agent)}</td>
                  <td className="p-2 sm:p-3">{show(data.summary[part].baseline)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <section className="mt-5 max-w-3xl">
            <h2 className="text-lg font-semibold">What these numbers do not show</h2>
            <ul className="mt-1 list-disc space-y-1 pl-5">
              <li>All cases are synthetic. The rule engine was built and tested on the same kinds of cases, so for the agent this mostly tests reading, evidence and writing. Real invoices are messier.</li>
              <li>False statements are found by code that compares amounts, dates, numbers, rules and common claims with the case. It can miss a subtle one.</li>
              <li>Each case ran once. Another run would differ a little.</li>
              <li>Model time leaves out waiting for rate limits.</li>
            </ul>
          </section>
          <h2 className="mt-8 text-lg font-semibold">Every case</h2>
          <ul className="sheet mt-2">
            {shown.map((c) => (
              <li key={c.id} className="border-t border-rule first:border-t-0">
                <details>
                  <summary className="flex cursor-pointer flex-wrap items-baseline justify-between gap-x-4 gap-y-1 p-3">
                    <span className="min-w-0 flex-1 basis-64">{c.title}{c.traps.length > 0 && <span className="text-soft">, {c.traps.join(", ")}</span>}</span>
                    <span className="flex flex-wrap gap-2 text-sm">
                      {(["agent", "baseline"] as const).map((w) => (
                        <span key={w}>{w === "agent" ? "Agent" : "One prompt"} <span className={`stamp ${exact(c[w]) ? "" : "text-stamp"}`}>{mark(c[w])}</span></span>
                      ))}
                    </span>
                  </summary>
                  <div className="space-y-3 border-t border-rule bg-desk p-3 text-sm">
                    <p>Billed {money(c.billed)}. Right answer: {DECISION[c.truth.decision].toLowerCase()}, {money(c.truth.contested)} contested.</p>
                    {(["agent", "baseline"] as const).map((w) => <Detail key={w} name={w === "agent" ? "Agent" : "One prompt"} o={c[w]} />)}
                  </div>
                </details>
              </li>
            ))}
          </ul>
          <p className="mt-6 text-sm text-soft">Seed {data.seed}, code version {data.commit}. Repeat it with <code>make eval</code>.</p>
        </>
      )}
    </main>
  );
}

function Detail({ name, o }: { name: string; o: Outcome }) {
  return (
    <div>
      <p><strong>{name}:</strong> {o.stopped ? `stopped and asked for a person. ${o.stopped}` : `${DECISION[o.decision ?? ""].toLowerCase()}, ${money(o.contested)} contested.`}</p>
      {o.message.length > 0 && <p className="mt-1 border-l-4 border-ink pl-3 break-words">{o.message.join(" ")}</p>}
      {o.false_statements.length > 0 && <ul className="mt-1 list-disc pl-5 text-stamp">{o.false_statements.map((f, i) => <li key={i} className="break-words">{f}</li>)}</ul>}
    </div>
  );
}
