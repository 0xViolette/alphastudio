import { moveSelection, newBacktest, openTab } from "./commands";
import { drawer, paletteOpen, setDrawer, setPaletteOpen } from "./state";
import { cycleTheme } from "./theme";

const typing = (target: EventTarget | null) =>
  target instanceof HTMLElement && (target.isContentEditable || ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName));

// App-wide shortcuts. Views add their own (Debug's bar stepping) on top.
export function handleKey(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key === "k") {
    event.preventDefault();
    setPaletteOpen(open => !open);
    return;
  }
  if (event.key === "Escape") {
    if (paletteOpen()) setPaletteOpen(false);
    else if (drawer()) setDrawer(null);
    return;
  }
  if (event.metaKey || event.ctrlKey || event.altKey || typing(event.target) || paletteOpen() || drawer()) return;
  const action: Record<string, () => void> = {
    n: newBacktest,
    t: cycleTheme,
    j: () => moveSelection(1),
    k: () => moveSelection(-1),
    "1": () => openTab(0),
    "2": () => openTab(1),
    "3": () => openTab(2),
    "4": () => openTab(3),
  };
  const run = action[event.key];
  if (run) {
    event.preventDefault();
    run();
  }
}
