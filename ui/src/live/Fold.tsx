import type { JSX } from "@solidjs/web";
import { createSignal, Show } from "solid-js";
import { icon } from "../../design/components.js";

// The panels standing over the live chart, and which are folded to a line. Every visit starts the same way.
export type PanelName = "side" | "legend" | "status";
const START: Record<PanelName, boolean> = { side: false, legend: true, status: false };
export const [folded, setFolded] = createSignal(START);
export const resetFolds = () => void setFolded(START);

// All of them folded, or, when they are, as they were before.
let before = START;
export const allFolded = () => Object.values(folded()).every(Boolean);
export function toggleFolds() {
  const now = folded();
  if (allFolded()) return setFolded(Object.values(before).every(Boolean) ? START : before);
  before = now;
  setFolded({ side: true, legend: true, status: true });
}

// One of them: an arrow at its corner, there under the pointer, folds it to its [line], and a click on the line
// opens it. While [held] it stays open.
export function Fold(props: { ref?: (element: HTMLDivElement) => void; name: PanelName; label: string; class: string; line: JSX.Element; held?: boolean; children: JSX.Element }) {
  let used = false; // by its own button, whose place the keyboard's focus keeps
  const set = (fold: boolean) => {
    used = true;
    setFolded(now => ({ ...now, [props.name]: fold }));
  };
  const follow = (button: HTMLButtonElement) => {
    if (used) queueMicrotask(() => button.focus());
    used = false;
  };
  return (
    <div ref={props.ref} class={["fold", props.class]}>
      <Show
        when={!folded()[props.name] || props.held}
        fallback={
          <button ref={follow} class="glass fold-line" type="button" aria-expanded="false" title={`Open ${props.label} (H opens all)`} onClick={() => set(false)}>
            {props.line}
          </button>
        }
      >
        <section class="glass fold-panel" aria-label={props.label}>
          {props.children}
        </section>
        <Show when={!props.held}>
          <button ref={follow} class="fold-arrow" type="button" aria-expanded="true" aria-label={`Fold ${props.label}`} title="Fold (H folds all)" onClick={() => set(true)}>
            {icon("chevron-down")}
          </button>
        </Show>
      </Show>
    </div>
  );
}
