// A minus sign as wide as the plus, so signed figures line up.
const signed = (text: string) => text.replace("-", "−");

export const percent = (value: number, digits = 2) => signed(`${(value * 100).toFixed(digits)}%`);

// A formatter takes far longer to make than to use, so there is one for each number of decimals.
const formatters = new Map<number, Intl.NumberFormat>();
function fixed(digits: number) {
  let made = formatters.get(digits);
  if (!made) formatters.set(digits, (made = new Intl.NumberFormat(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits })));
  return made;
}

// Fixed decimals; a value that rounds to zero shows no minus sign.
export const number = (value: number | null | undefined, digits = 2) =>
  value == null || !Number.isFinite(value)
    ? "—"
    : signed(fixed(digits).format(Math.abs(value) < 0.5 * 10 ** -digits ? 0 : value));

// A signed account amount, without a currency symbol.
export const money = (value: number) => `${value >= 0 ? "+" : ""}${number(value, 0)}`;

// A quantity: as many decimals as it has, up to four.
export const quantity = (value: number) => value.toLocaleString(undefined, { maximumFractionDigits: 4 });

// The tone of a preformatted value by its sign: "+12.4%" is positive, "−3.1%" negative.
export const textTone = (text: string | number) =>
  typeof text === "string" ? (/^\+\d/.test(text) ? "positive" : /^[-−]\d/.test(text) ? "negative" : undefined) : undefined;

export const tone = (sign: number | null | undefined) =>
  sign == null || sign === 0 ? undefined : sign > 0 ? "positive" : "negative";

const longDate = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

// "12 Dec 2026 · 19:05" for a saved run's ISO timestamp.
export const runTimestamp = (iso: string) => `${longDate.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`))} · ${iso.slice(11, 16)}`;

// Chart times are wall-clock seconds stored as UTC; show them as such.
export const dateTime = (time: number) => new Date(time * 1000).toISOString().slice(0, 16).replace("T", " ");

export const elapsed = (since: string, at: number) => {
  const seconds = Math.max(0, Math.round((at - Date.parse(since)) / 1000));
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
};

// "just now", "12m ago", "3h ago", "2d ago", then the date.
export function ago(iso: string, at: number) {
  const minutes = Math.round((at - Date.parse(iso)) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  if (minutes < 1440) return `${Math.round(minutes / 60)}h ago`;
  if (minutes < 10080) return `${Math.round(minutes / 1440)}d ago`;
  return iso.slice(0, 10);
}
