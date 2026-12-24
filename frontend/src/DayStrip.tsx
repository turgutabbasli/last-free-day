import { useEffect, useRef, useState } from "react";
import { dayNumber, longDate, money, month, weekday, type CaseView, type DayStatus } from "./api";

const NAMES: Record<DayStatus, string> = { free: "Free", correctly_charged: "Owed", contested: "Contested", unknown: "Not known" };
const KEYS = Object.keys(NAMES) as DayStatus[];
const OTHER_REASONS: Record<string, string> = {
  COULD_NOT_COLLECT: "The container could not be collected",
  TERMINAL_CLOSED: "The terminal was closed",
  HOLIDAY: "An excluded holiday",
  FREE_TIME: "Inside free time",
};

export function DayStrip({ view }: { view: CaseView }) {
  const [open, setOpen] = useState<string | null>(null);
  const days = view.days;
  // A day that a verified document has just moved is the most interesting one, so it opens first.
  const moved = Object.keys(view.retired).filter((f) => f.startsWith("TRM.")).map((f) => f.slice(4)).at(-1);
  const day = days.find((d) => d.day === (open ?? moved)) ?? days.find((d) => d.status === "contested");
  const proof = day && view.retired[`TRM.${day.day}`];
  const row = useRef<HTMLOListElement>(null);
  useEffect(() => { // on a narrow screen the strip scrolls, and the explained day has to be in sight
    const cell = row.current?.querySelector<HTMLElement>("[aria-pressed=true]")?.parentElement;
    if (row.current && cell) row.current.scrollLeft = cell.offsetLeft - row.current.offsetLeft - (row.current.clientWidth - cell.clientWidth) / 2;
  }, [day?.day]);
  const why = (code: string) => view.grounds.find((g) => g.code === code)?.title ?? OTHER_REASONS[code];

  if (!days.length) {
    return (
      <section className="sheet grid min-h-56 place-items-center p-4">
        <p className="text-soft">{view.hold ? "No days to show yet." : "Reading the invoice. The days appear here."}</p>
      </section>
    );
  }
  return (
    <section className="sheet p-4" aria-labelledby="days">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <h2 id="days" className="text-lg font-semibold">Every day of the charge</h2>
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          {KEYS.filter((k) => days.some((d) => d.status === k)).map((k) => (
            <li key={k} className="flex items-center gap-1.5">
              <span aria-hidden="true" className={`size-4 border border-ink day-${k}`} />
              {NAMES[k]}{k === "contested" && ", struck through"}
            </li>
          ))}
        </ul>
      </div>
      <ol ref={row} className="flex overflow-x-auto pb-1">
        {days.map((d, i) => (
          <li key={d.day} className="min-w-9 flex-1 sm:min-w-7">
            <p className="h-5 text-xs text-soft">{(i === 0 || dayNumber(d.day) === 1) && month(d.day)}</p>
            <button
              className={`flex h-24 w-full flex-col items-center justify-between border border-ink py-2 -outline-offset-4 day-${d.status} ${i ? "border-l-0" : ""}`}
              aria-pressed={day?.day === d.day}
              aria-label={`${longDate(d.day)}: ${NAMES[d.status]}, billed ${money(d.billed)}`}
              onClick={() => setOpen(d.day)}>
              <span className="text-xs">{weekday(d.day)}</span>
              <span className="text-xl leading-none font-semibold">{dayNumber(d.day)}</span>
              <span className="billed text-xs font-semibold narrow">
                {Number(d.billed) ? `$${Number(d.billed)}` : d.status === "unknown" ? "?" : "Free"}
              </span>
            </button>
            <span aria-hidden="true" className={`mt-1 block h-1 ${day?.day === d.day ? "bg-ink" : ""}`} />
          </li>
        ))}
      </ol>
      {day && (
        <p className="mt-2 min-h-12" aria-live="polite">
          <span className="font-semibold">{longDate(day.day)}: {NAMES[day.status].toLowerCase()}. </span>
          Billed {money(day.billed)}{day.owed !== null && `, owed ${money(day.owed)}`}.{" "}
          {proof && `Document ${proof.replace("DOC.", "")} showed that the terminal was open. `}
          {day.reasons.map(why).filter(Boolean).map((r) => `${r}.`).join(" ")}
        </p>
      )}
    </section>
  );
}
