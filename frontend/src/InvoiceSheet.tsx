import type { CaseView, Fact } from "./api";

export function InvoiceSheet({ view, facts, recorded }: { view: CaseView; facts: Fact[]; recorded: boolean }) {
  const { document: name, version, unconfirmed } = view.invoice;
  const src = recorded ? "/api/recorded/invoice.pdf" : `/api/cases/${view.id}/documents/${name}`;
  const prefix = `INV${version}.`;
  const read = Object.values(view.facts).filter((f) => f.id.startsWith(prefix) && f.source.box);
  const picked = new Set(facts.map((f) => f.id));
  return (
    <section className="sheet p-3" aria-labelledby="invoice">
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <h2 id="invoice" className="text-lg font-semibold">{version > 1 ? "Corrected invoice" : "Invoice"}</h2>
        <a className="text-sm underline underline-offset-4" href={src} target="_blank" rel="noreferrer">Open the PDF</a>
      </div>
      <div className="relative border border-rule bg-white">
        <img key={name} src={`${src}?as_image=true`} alt="The synthetic invoice as a page image" className="block aspect-[612/792] w-full" />
        {read.map((f) => {
          const [l, t, r, b] = f.source.box!;
          return (
            <span key={f.id} title={f.text} className={picked.has(f.id) ? "absolute border-2 border-stamp bg-stamp/20" : "absolute border-b-2 border-ink/50"}
              style={{ left: `${l * 100 - 0.4}%`, top: `${t * 100 - 0.2}%`, width: `${(r - l) * 100 + 0.8}%`, height: `${(b - t) * 100 + 0.5}%` }} />
          );
        })}
      </div>
      <p className="mt-2 text-sm text-soft">
        Underlined values were read by the model and confirmed on the page by code.
        {unconfirmed.length > 0 && ` Not confirmed: ${unconfirmed.join(", ").replaceAll("_", " ")}.`}
      </p>
    </section>
  );
}
