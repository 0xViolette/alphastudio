import { createRoot, createSignal } from "solid-js";
import { liveApi, type LiveRun } from "./api";

// PROD runs, newest first, polled every 10 s for the page's life: running while their input log grows.
export const liveRuns = createRoot(() => {
  const [list, setList] = createSignal<LiveRun[]>([]);
  const load = () => liveApi.runs().then(setList, () => {});
  void load();
  window.setInterval(load, 10_000);
  return list;
});
