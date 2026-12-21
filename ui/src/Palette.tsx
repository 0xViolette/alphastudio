import { createMemo, createSignal, For } from "solid-js";
import { useCommands, type Command } from "./commands";
import { setPaletteOpen } from "./state";
import { Modal } from "./ui";

// ⌘K: type to filter, ↑/↓ to choose, Enter to run.
export function Palette() {
  let dialog!: HTMLDialogElement;
  const [query, setQuery] = createSignal("");
  const [selected, setSelected] = createSignal(0);
  const { commands } = useCommands();
  const matches = createMemo(() => {
    const words = query().toLowerCase().split(/\s+/).filter(Boolean);
    return commands().filter(command => words.every(word => command.label.toLowerCase().includes(word)));
  });
  const run = (command: Command | undefined) => {
    if (!command) return;
    dialog.close();
    command.run();
  };
  const onKey = (event: KeyboardEvent) => {
    const count = matches().length;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      setSelected(index => (index + step + count) % Math.max(count, 1));
    } else if (event.key === "Enter") {
      run(matches()[selected()]);
    }
  };

  return (
    <Modal class="palette" label="Commands" ref={element => (dialog = element)} onClose={() => setPaletteOpen(false)}>
        <input
          placeholder="Search runs, backtests and commands…"
          value={query()}
          onInput={event => {
            setQuery(event.currentTarget.value);
            setSelected(0);
          }}
          onKeyDown={onKey}
          role="combobox"
          aria-expanded="true"
          aria-controls="palette-list"
          aria-autocomplete="list"
          aria-activedescendant={matches().length ? `command-${selected()}` : undefined}
        />
        <ul id="palette-list" role="listbox" aria-label="Commands">
          <For each={matches()} fallback={<li class="muted">Nothing matches.</li>}>
            {(command, i) => (
              <li
                id={`command-${i()}`}
                role="option"
                aria-selected={i() === selected() ? "true" : "false"}
                onMouseMove={() => setSelected(i())}
                onClick={() => run(command)}
              >
                <span>{command.label}</span>
                <span>{command.hint}</span>
              </li>
            )}
          </For>
        </ul>
    </Modal>
  );
}
