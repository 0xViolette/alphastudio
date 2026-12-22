import { makePersisted } from "@solid-primitives/storage";
import { createSignal } from "solid-js";
import { toast } from "../state";

// The run's alerts on this page: a toast always, and once turned on a browser notification and a chime.
// Browsers let a page notify or play sound only after the user acts on it, so turning alerts on is a click,
// and after a reload the first click anywhere wakes the sound again.

const [alertsOn, setAlertsOn] = makePersisted(createSignal(false), {
  name: "live-alerts",
  serialize: on => (on ? "on" : "off"),
  deserialize: value => value === "on",
});
export { alertsOn };

let audio: AudioContext | undefined;

function wake() {
  audio ??= new AudioContext();
  void audio.resume();
}

window.addEventListener("pointerdown", () => alertsOn() && wake(), { once: true });

export async function toggleAlerts() {
  if (alertsOn()) {
    setAlertsOn(false);
    return;
  }
  wake();
  if ("Notification" in window && Notification.permission === "default") await Notification.requestPermission();
  setAlertsOn(true);
  chime(true);
}

// Rising for good news ("resumed: …"), falling for everything else.
function chime(good: boolean) {
  if (!audio || audio.state !== "running") return;
  const start = audio.currentTime;
  (good ? [660, 880] : [880, 587]).forEach((frequency, i) => {
    const tone = audio!.createOscillator();
    const gain = audio!.createGain();
    tone.frequency.value = frequency;
    gain.gain.setValueAtTime(0.0001, start + i * 0.16);
    gain.gain.exponentialRampToValueAtTime(0.2, start + i * 0.16 + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + i * 0.16 + 0.15);
    tone.connect(gain).connect(audio!.destination);
    tone.start(start + i * 0.16);
    tone.stop(start + i * 0.16 + 0.16);
  });
}

export function raiseAlert(text: string, strategy: string, href?: string) {
  const good = text.startsWith("resumed");
  toast(text, good ? "positive" : "negative", href);
  if (!alertsOn()) return;
  chime(good);
  if ("Notification" in window && Notification.permission === "granted") new Notification(`${strategy} live`, { body: text });
}
