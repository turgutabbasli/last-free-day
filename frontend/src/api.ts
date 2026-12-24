export type DayStatus = "free" | "correctly_charged" | "contested" | "unknown";
export interface Source { document: string; page: number | null; quote: string | null; box: [number, number, number, number] | null }
export interface Fact { id: string; kind: string; text: string; source: Source }
export interface Sentence { text: string; facts: string[] }
export interface Day { day: string; status: DayStatus; billed: string; owed: string | null; reasons: string[] }
export interface Ground {
  code: string; kind: "rule" | "contract" | "reasonableness"; title: string; explanation: string; amount: string;
  days: string[]; cites: string[]; curable: boolean;
}
export interface AgentMessage { from: "agent"; seq: number; on: string; subject: string; sentences: Sentence[] }
export interface CarrierMessage {
  from: "carrier"; seq: number; on: string; text: string; attachments: string[]; by: "visitor" | "simulated_carrier";
  read_as: string | null; trick: string | null; offer: string | null; checked: { ref: string; verified: boolean; fact: string }[];
  change: { before: string | null; after: string; because: string[] } | null;
}
export interface CaseView {
  id: string; seq: number; scenario: string; title: string; carrier: string; importer: string; today: string;
  status: string; hold: { kind: "paused" | "human_review"; reason: string; retry_at: string | null } | null; outcome: string | null;
  offline: boolean; cost_usd: string; auto_carrier: boolean;
  amounts: { billed: string; contested: string; accepted: string; open: string; argued: string } | null;
  decision: string | null; days: Day[]; grounds: Ground[]; settlement: { credit: string; pay: string } | null;
  retired: Record<string, string>; invoice: { document: string; version: number; unconfirmed: string[] };
  facts: Record<string, Fact>; active_facts: string[];
  approval: { kind: "send_message" | "pay" | "accept_offer"; contested: string } | null;
  draft: { subject: string; sentences: Sentence[] } | null; offer: { credit: string; quote: string } | null;
  deadlines: { name: string; day: string }[]; timer_text: string | null;
  suggested: { label: string; text: string; attach: string | null }[];
  messages: (AgentMessage | CarrierMessage)[]; log: { seq: number; type: string; at: string; text: string; trouble: boolean }[];
  fault: { kind: Fault; fired: number; over: boolean } | null;
}
export type Fault = "crash" | "rate_limit" | "bad_output" | "source_down";
export interface Recording { recorded_on: string; models: string[]; frames: { caption: string; view: CaseView }[] }
export interface Home { offline: boolean; limit_reached: boolean; recorded: boolean; scenarios: Scenario[] }
export interface Scenario { id: string; title: string; carrier: string; importer: string; billed: string }

export async function call<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(`/api${path}`, body === undefined ? undefined : {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => null);
  if (!r.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "The server did not answer. Try again.");
  return data as T;
}

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
export const money = (v: string | null | undefined) => usd.format(Number(v ?? 0));

const parts = (iso: string) => new Date(`${iso}T00:00:00Z`);
const fmt = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", ...o });
const LONG = fmt({ day: "numeric", month: "short", year: "numeric" });
const SHORT = fmt({ day: "numeric", month: "short" });
const WEEKDAY = fmt({ weekday: "short" });
const MONTH = fmt({ month: "short" });
export const longDate = (d: string) => LONG.format(parts(d));
export const shortDate = (d: string) => SHORT.format(parts(d));
export const weekday = (d: string) => WEEKDAY.format(parts(d));
export const month = (d: string) => MONTH.format(parts(d));
export const clock = (t: string) => new Date(t).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
export const dayNumber = (d: string) => Number(d.slice(8));
