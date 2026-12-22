import { number, runTimestamp } from "../format";
import type { PairKey } from "./api";

// The market's clock: India keeps one offset all year.
export const IST = 19800;

// A unix time as a chart time: wall-clock IST stored as UTC, as every chart here reads its times.
export const chartTime = (time: number) => time + IST;

export const clock = (time: number) => new Date(chartTime(time) * 1000).toISOString().slice(11, 19);

export const today = () => new Date(chartTime(Date.now() / 1000) * 1000).toISOString().slice(0, 10);

// NSE's hours, from the open to the F&O close since 7 Dec 2026 (market/calendar.py `NSE`).
const [OPENS, CLOSES] = [9.25 * 3600, 15.75 * 3600];

const weekdayName = new Intl.DateTimeFormat("en-GB", { weekday: "long", timeZone: "UTC" });
const shortDate = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });

// "Market open until 15:45" or "Market closed, opens tomorrow 09:15". Weekends are known; a holiday isn't (ADR 0020).
export function marketLine(ms: number) {
  const ist = new Date(ms + IST * 1000);
  const seconds = (ms / 1000 + IST) % 86400;
  const weekend = (ahead: number) => (ist.getUTCDay() + ahead) % 7 % 6 === 0;
  if (!weekend(0) && seconds >= OPENS && seconds < CLOSES) return "Market open until 15:45";
  let ahead = seconds < OPENS ? 0 : 1;
  while (weekend(ahead)) ahead++;
  const weekday = weekdayName.format(new Date(ist.getTime() + ahead * 86_400_000));
  return `Market closed, opens ${["today", "tomorrow"][ahead] ?? weekday} 09:15`;
}

// "Fri 11 Dec" for "2026-12-11".
export const dayLabel = (day: string) => shortDate.format(new Date(`${day}T00:00:00Z`));

// The day's first second, and whether a time is in it.
export const dayStart = (day: string) => Date.parse(`${day}T00:00:00+05:30`) / 1000;
export const inDay = (time: number, day: string) => time >= dayStart(day) && time < dayStart(day) + 86400;

// "29 Dec" for the expiry "20261229".
export const expiryLabel = (expiry: string) =>
  dayLabel(`${expiry.slice(0, 4)}-${expiry.slice(4, 6)}-${expiry.slice(6)}`).split(" ").slice(1).join(" ");

// "29 Dec 25,900" for an expiry and strike.
export const pairLabel = ([expiry, strike]: PairKey) => `${expiryLabel(expiry)} ${number(strike, 0)}`;

// "Thu 10 Dec, 11:37" for the run "2026-12-10-113747".
export const started = (name: string) => `${dayLabel(name.slice(0, 10))}, ${name.slice(11, 13)}:${name.slice(13, 15)}`;

const startedIso = (name: string) => `${name.slice(0, 10)}T${name.slice(11, 13)}:${name.slice(13, 15)}:${name.slice(15, 17)}`;
export const liveStamp = (name: string) => runTimestamp(startedIso(name));
export const liveIdentity = (strategy: string, name: string) => `${strategy} · ${liveStamp(name)}`;

export const price = (value: number | null | undefined) => number(value, 2);

// Signed points and rupees, with a real minus sign so the tone reads it.
const signed = (value: number, text: string) => `${value > 0 ? "+" : value < 0 ? "−" : ""}${text}`;
export const points = (value: number | null | undefined) => (value == null ? "—" : signed(value, number(Math.abs(value), 2)));
export const rupees = (value: number | null | undefined) => (value == null ? "—" : signed(value, `₹${number(Math.abs(value), 0)}`));

export const duration = (seconds: number | null | undefined) =>
  seconds == null ? "—" : seconds < 1 ? `${Math.round(seconds * 1000)} ms` : seconds < 120 ? `${seconds.toFixed(1)} s` : `${Math.round(seconds / 60)} min`;

export const toneOf = (value: number | null | undefined) => (value == null || value === 0 ? undefined : value > 0 ? "positive" : "negative");
