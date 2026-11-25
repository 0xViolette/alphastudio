import { createMemo, createSignal, For, onSettled } from "solid-js";
import { commands, type Command } from "./commands";
import { setPaletteOpen } from "./state";

// ⌘K: type to filter, ↑/↓ to choose, Enter to run.
export function Palette() {
  let input!: HTMLInputElement;
  const [query, setQuery] = createSignal("");
  const [selected, setSelected] = createSignal(0);
  const matches = createMemo(() => {
    const words = query().toLowerCase().split(/\s+/).filter(Boolean);
    return commands().filter(command => words.every(word => command.label.toLowerCase().includes(word)));
  });
  const run = (command: Command | undefined) => {
    if (!command) return;
    setPaletteOpen(false);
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
  onSettled(() => input.focus());

  return (
    <>
      <div class="scrim" onClick={() => setPaletteOpen(false)} />
      <div class="palette" role="dialog" aria-label="Commands">
        <input
          ref={input}
          placeholder="Search backtests and commands"
          value={query()}
          onInput={event => {
            setQuery(event.currentTarget.value);
            setSelected(0);
          }}
          onKeyDown={onKey}
          role="combobox"
          aria-expanded="true"
          aria-controls="palette-list"
        />
        <ul id="palette-list" role="listbox">
          <For each={matches()} fallback={<li class="muted">Nothing matches.</li>}>
            {(command, i) => (
              <li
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
      </div>
    </>
  );
}
