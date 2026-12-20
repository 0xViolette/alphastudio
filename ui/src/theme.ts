import { createMediaQuery } from "@solid-primitives/media";
import { makePersisted } from "@solid-primitives/storage";
import { createMemo, createRenderEffect, createRoot, createSignal } from "solid-js";

// Dark or light (ui/design/tokens.css, ADR 0018): the computer's appearance setting until one is chosen,
// remembered per browser under the key, and in the plain "dark"/"light" form, the exported reports read.
export type Theme = "dark" | "light";
export type Choice = Theme | "system";

const [chosen, setChosen] = makePersisted(createSignal<Theme | null>(null), {
  name: "theme",
  serialize: value => value ?? "",
  deserialize: value => (value === "dark" || value === "light" ? value : null),
});

export const theme = createRoot(() => {
  const systemLight = createMediaQuery("(prefers-color-scheme: light)");
  const theme = createMemo<Theme>(() => chosen() ?? (systemLight() ? "light" : "dark"));
  // An attribute binding, so a render effect: the page takes the theme's colours before any chart's
  // effect redraws with them.
  createRenderEffect(theme, value => {
    document.documentElement.dataset.theme = value;
  });
  return theme;
});

export const themeChoice = (): Choice => chosen() ?? "system";
export const chooseTheme = (next: Choice) => setChosen(next === "system" ? null : next);
export const toggleTheme = () => chooseTheme(theme() === "dark" ? "light" : "dark");

// The palette (ui/design/palettes.css), each in dark and light, remembered per browser.
export const PALETTES = [
  ["graphite", "Graphite"], ["blue-hour", "Blue hour"], ["ember", "Ember"], ["garnet", "Garnet"],
  ["deep-water", "Deep water"], ["basalt", "Basalt"], ["monsoon", "Monsoon"], ["sandstone", "Sandstone"],
  ["cobalt", "Cobalt"], ["dusk", "Dusk"], ["terminal", "Terminal"], ["northern", "Northern"],
  ["one-dark", "One Dark"],
] as const;
type Palette = (typeof PALETTES)[number][0];
const isPalette = (value: string): value is Palette => PALETTES.some(([id]) => id === value);

export const [palette, setPalette] = makePersisted(createSignal<Palette>("blue-hour"), {
  name: "palette",
  serialize: value => value,
  deserialize: value => (isPalette(value) ? value : "blue-hour"),
});
createRoot(() => {
  createRenderEffect(palette, value => {
    document.documentElement.dataset.palette = value;
  });
});

// What a chart's colours come from: it is drawn again when this changes.
export const look = () => `${palette()} ${theme()}`;

// Colour helpers for canvas charts live in the design kit.
export { alpha, token as color } from "../design/charts.js";
