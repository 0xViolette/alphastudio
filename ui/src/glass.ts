import { attach, detach, probeCapabilities } from "@surdeddd/liquidglass";
import { createEffect, onCleanup } from "solid-js";
import { look, theme } from "./theme";

// Liquid Glass on a bar, tabs or a menu: `ref={glass}`. The library bends what is behind the element at its rim, live,
// where the browser can (Chrome and others built on it); elsewhere the kit's plain frost stands (surfaces.css).
// [tint] is the share of the theme's own colour in it: more for a menu, which holds words over words.
const lens = (tint: number) => (element: HTMLElement) => {
  const { backdropFilterUrl, reducedTransparency } = probeCapabilities();
  if (!backdropFilterUrl || reducedTransparency) return;
  // an element that has its glass already takes the new look
  createEffect(look, () => {
    attach(element, {
      backend: "css-svg",
      tint: "var(--sheen)",
      tintOpacity: tint,
      blur: 9,
      saturation: 1.8,
      brightness: 1,
      refraction: 0.5,
      frost: 0,
      shadow: 0.35,
      specular: theme() === "light" ? 0.3 : 0.12,
      adaptive: false,
      physics: false,
    });
  });
  onCleanup(() => detach(element));
};

export const glass = lens(0.4);
export const thickGlass = lens(0.62);
