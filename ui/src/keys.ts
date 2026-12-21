import { onSettled } from "solid-js";
import { useCommands } from "./commands";
import { toggleFolds } from "./live/Fold";
import { drawer, paletteOpen, setPaletteOpen } from "./state";
import { toggleTheme } from "./theme";

const typing = (target: EventTarget | null) =>
  target instanceof HTMLElement && (target.isContentEditable || ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName));

// App-wide shortcuts, for the page's lifetime. Views add their own (Debug's bar stepping) on top.
export function useShortcuts() {
  const { moveSelection, newBacktest, openTab } = useCommands();
  const action: Record<string, () => void> = {
    n: newBacktest,
    t: toggleTheme,
    h: toggleFolds, // the live page's panels
    j: () => moveSelection(1),
    k: () => moveSelection(-1),
    "1": () => openTab(0),
    "2": () => openTab(1),
    "3": () => openTab(2),
    "4": () => openTab(3),
  };
  const handleKey = (event: KeyboardEvent) => {
    if ((event.metaKey || event.ctrlKey) && event.key === "k") {
      event.preventDefault();
      setPaletteOpen(open => !open);
      return;
    }
    if (event.metaKey || event.ctrlKey || event.altKey || typing(event.target) || paletteOpen() || drawer()) return;
    const run = action[event.key];
    if (run) {
      event.preventDefault();
      run();
    }
  };
  onSettled(() => {
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  });
}
