import { useEffect, useState } from "react";
import { call, money, type Fault, type Home as Info } from "./api";
import { CaseRoom } from "./CaseRoom";
import { FaultButtons } from "./Lab";
import { Recorded } from "./Recorded";
import { Results } from "./Results";

const PAGES = ["recorded", "results"];
const caseFromPath = () => PAGES.find((p) => location.pathname === `/${p}`) ?? /^\/case\/(\w+)$/.exec(location.pathname)?.[1] ?? null;

export function App() {
  const [caseId, setCaseId] = useState(caseFromPath);
  useEffect(() => {
    const onPop = () => setCaseId(caseFromPath());
    addEventListener("popstate", onPop);
    return () => removeEventListener("popstate", onPop);
  }, []);
  const go = (id: string | null) => {
    history.pushState(null, "", id && PAGES.includes(id) ? `/${id}` : id ? `/case/${id}` : "/");
    setCaseId(id);
    scrollTo(0, 0);
  };
  if (caseId === "recorded") return <Recorded leave={() => go(null)} />;
  if (caseId === "results") return <Results leave={() => go(null)} />;
  return caseId ? <CaseRoom key={caseId} id={caseId} leave={() => go(null)} open={go} /> : <Home open={go} />;
}

function Home({ open }: { open: (id: string) => void }) {
  const [info, setInfo] = useState<Info | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { call<Info>("/scenarios").then(setInfo, (e: Error) => setError(e.message)); }, []);

  const start = async (scenario: string, fault?: Fault) => {
    setBusy(true);
    setError("");
    try {
      open((await call<{ id: string }>("/cases", { scenario, fault })).id);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto flex min-h-dvh max-w-5xl flex-col justify-between gap-12 px-5 py-8 sm:px-8 sm:py-12">
      <p className="text-lg font-bold narrow">Last Free Day</p>
      <section>
        <h1 className="max-w-3xl text-4xl leading-[1.08] font-semibold tracking-tight sm:text-6xl">
          An agent that contests wrong container late fees until the case is closed.
        </h1>
        <button className="btn btn-main mt-9 px-6 text-lg" disabled={busy} onClick={() => start("demo-1")}>
          {busy ? "Opening the case" : "Play the carrier"}
        </button>
        <p className="mt-4 max-w-xl text-soft">
          Approve the agent's first message. Then answer as the shipping line and try to make it give in.
        </p>
        {info?.recorded && (
          <p className="mt-4 max-w-xl">
            {info.limit_reached && <strong>The model budget of this demo is used up for today. </strong>}
            <button className="font-semibold underline underline-offset-4" onClick={() => open("recorded")}>Watch a recorded run</button>
          </p>
        )}
        {error && <p role="alert" className="mt-4 font-semibold text-stamp">{error}</p>}
      </section>
      <section>
        <h2 className="mb-2 font-semibold">Or open another case</h2>
        <ul className="border-t border-rule">
          {info?.scenarios.filter((s) => s.id !== "demo-1").map((s) => (
            <li key={s.id} className="border-b border-rule">
              <button className="flex w-full flex-wrap items-baseline justify-between gap-x-6 py-3 text-left hover:bg-paper"
                disabled={busy} onClick={() => start(s.id)}>
                <span className="font-semibold underline decoration-rule underline-offset-4">{s.title}</span>
                <span className="text-soft">{s.carrier}, billed {money(s.billed)}</span>
              </button>
            </li>
          ))}
        </ul>
        <h2 className="mt-10 font-semibold">Failure lab</h2>
        <p className="mb-3 max-w-2xl text-soft">Break the running system and read in its log how it recovers. Each button opens a new case.</p>
        <FaultButtons busy={busy} start={(f) => start("demo-1", f)} />
        <h2 className="mt-10 font-semibold">How well does it work?</h2>
        <p className="max-w-2xl text-soft">
          40 generated cases through the agent and through one single prompt with the same model.{" "}
          <button className="font-semibold text-ink underline underline-offset-4" onClick={() => open("results")}>See the results, mistakes included</button>
        </p>
        <p className="mt-10 max-w-2xl text-sm text-soft">
          All companies, invoices and records here are synthetic. No email leaves this site. This is not legal advice.
          {info?.offline && " No AI model is connected right now: an offline stand-in with fixed patterns answers."}
        </p>
      </section>
    </main>
  );
}
