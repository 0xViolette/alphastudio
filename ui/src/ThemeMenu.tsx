import { For } from "solid-js";
import { icon } from "../design/components.js";
import { thickGlass } from "./glass";
import { chooseTheme, palette, PALETTES, setPalette, theme, themeChoice, type Choice } from "./theme";

const MODES: [Choice, string][] = [["light", "Light"], ["dark", "Dark"], ["system", "System"]];

// The theme button and its menu: light, dark or the computer's own setting, and the palette.
export function ThemeMenu() {
  return (
    <>
      <button class="button icon quiet theme-button" type="button" popovertarget="themes" title="Theme" aria-label="Theme">
        {icon("palette")}
      </button>
      <div ref={thickGlass} id="themes" class="menu theme-menu" popover="auto" aria-label="Theme">
        <div class="segmented" role="group" aria-label="Light or dark">
          <For each={MODES}>
            {([mode, label]) => (
              <button class="button small" type="button" aria-pressed={themeChoice() === mode ? "true" : "false"} onClick={() => chooseTheme(mode)}>
                {label}
              </button>
            )}
          </For>
        </div>
        <div class="swatches" role="group" aria-label="Palette">
          <For each={PALETTES}>
            {([id, label]) => (
              <button class="swatch" type="button" aria-pressed={palette() === id ? "true" : "false"} onClick={() => setPalette(id)}>
                <i data-palette={id} data-theme={theme()} />
                {label}
              </button>
            )}
          </For>
        </div>
      </div>
    </>
  );
}
