import { createSignal } from "solid-js";

// The themes in styles.css, each a [data-theme] token set.
export const THEMES = [
  { id: "one-dark", label: "One Dark" },
  { id: "midnight", label: "Midnight" },
  { id: "obsidian", label: "Obsidian" },
  { id: "aurora", label: "Aurora" },
  { id: "light", label: "One Light" },
] as const;

export type Theme = (typeof THEMES)[number]["id"];

const saved = localStorage.getItem("theme");
const [theme, setThemeSignal] = createSignal<Theme>(THEMES.some(t => t.id === saved) ? (saved as Theme) : "midnight");
document.documentElement.dataset.theme = theme();

export { theme };

export const themeLabel = () => THEMES.find(t => t.id === theme())!.label;

export function setTheme(next: Theme) {
  localStorage.setItem("theme", next);
  document.documentElement.dataset.theme = next;
  setThemeSignal(next);
}

export function cycleTheme() {
  const index = THEMES.findIndex(t => t.id === theme());
  setTheme(THEMES[(index + 1) % THEMES.length].id);
}

// Colour helpers for canvas charts live in the design kit.
export { alpha, token as color } from "../../design/charts.js";
