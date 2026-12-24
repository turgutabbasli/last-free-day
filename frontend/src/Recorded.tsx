import { useEffect, useState } from "react";
import { call, longDate, type Recording } from "./api";
import { Room } from "./CaseRoom";

/** A real run that was saved earlier. It is offered when the model budget is used up. */
export function Recorded({ leave }: { leave: () => void }) {
  const [run, setRun] = useState<Recording | null>(null);
  const [error, setError] = useState("");
  const [n, setN] = useState(0);
  useEffect(() => { call<Recording>("/recorded").then(setRun, (e: Error) => setError(e.message)); }, []);
  if (!run) {
    return (
      <main className="p-8">
        <p role={error ? "alert" : "status"}>{error || "Opening the recorded run"}</p>
        {error && <button className="btn mt-4" onClick={leave}>Back to the start</button>}
      </main>
    );
  }
  const { caption, view } = run.frames[n];
  return (
    <Room view={view} act={null} leave={leave}>
      <section className="mb-4 flex flex-wrap items-center justify-between gap-3 border-2 border-ink bg-paper p-4" aria-label="Recorded run">
        <div className="min-w-0">
          <p><span className="stamp text-base text-stamp">Recorded run</span> Made on {longDate(run.recorded_on)} with {run.models.join(" and ")}. Nothing here is live.</p>
          <p className="mt-1 text-lg font-semibold" aria-live="polite">Step {n + 1} of {run.frames.length}: {caption}</p>
        </div>
        <div className="flex gap-2">
          <button className="btn" disabled={n === 0} onClick={() => setN(n - 1)}>Back</button>
          <button data-next className="btn btn-main" disabled={n === run.frames.length - 1} onClick={() => setN(n + 1)}>Next step</button>
        </div>
      </section>
    </Room>
  );
}
