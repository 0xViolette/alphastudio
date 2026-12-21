import { createSignal } from "solid-js";
import type { Config } from "./api";

// App-wide UI state that several places read and write.

// The New backtest panel: closed, or open with an optional config to start from.
export const [drawer, setDrawer] = createSignal<{ from?: Config } | null>(null);
export const [paletteOpen, setPaletteOpen] = createSignal(false);
// Ticked backtests in the list, to compare or delete together.
export const [selected, setSelected] = createSignal<string[]>([]);
// What the statusline shows about the pointer, e.g. the hovered bar in Debug.
export const [cursor, setCursor] = createSignal("");

export type Toast = { id: number; text: string; tone: "positive" | "negative"; href?: string };
export const [toasts, setToasts] = createSignal<Toast[]>([]);
let nextToast = 0;

// A toast for a few seconds.
export function toast(text: string, tone: Toast["tone"], href?: string) {
  const id = nextToast++;
  setToasts(list => [...list, { id, text, tone, href }]);
  setTimeout(() => setToasts(list => list.filter(other => other.id !== id)), 6000);
}

// A toast, and a macOS notification when the tab is hidden.
export function notify(text: string, tone: Toast["tone"], href?: string) {
  toast(text, tone, href);
  if (document.hidden && "Notification" in window && Notification.permission === "granted") {
    new Notification("AlphaStudio", { body: text });
  }
}

export function askNotificationPermission() {
  if ("Notification" in window && Notification.permission === "default") void Notification.requestPermission();
}
