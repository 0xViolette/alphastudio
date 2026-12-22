import { makePersisted } from "@solid-primitives/storage";
import { useNavigate } from "@solidjs/router";
import { createMemo, createSignal, Errored, For, isPending, Loading, onSettled, Show } from "solid-js";
import { icon } from "../../design/components.js";
import { now as clockNow } from "../backtests";
import { number, percent, tone } from "../format";
import { toggled } from "../legend";
import { href } from "../route";
import { Panel } from "../ui";
import { liveApi, type Facts, type LiveRun, type Span, type Summary, type Tape } from "./api";
import { alertsOn, toggleAlerts } from "./alerts";
import { clock, dayLabel, expiryLabel, inDay, marketLine, pairLabel, points, price, rupees, toneOf } from "./format";
import { Fold, folded, resetFolds } from "./Fold";
import { LiveChart, type Guide } from "./LiveChart";
import { closingStop, holding, stopLine, waitingEntries } from "./orders";
import { healthRows } from "./panels";
import { maxDrawdown, positionLabel } from "./pnl";
import { RunSummary } from "./RunSummary";
import { watchRun, type Watched } from "./store";

// A live run: its price fills the window, and what it holds and has made stand over it on glass, now or at the
// close of the [day] chosen ("all" charts every session). Below are that session's events and the run's record.
export function LiveDesk(props: { run: LiveRun; day?: string }) {
  const { strategy, name } = props.run;
  const watched = watchRun(strategy, name, href.live(strategy, name));
  const [summary, setSummary] = createSignal<Summary>();
  onSettled(() => watched.connect());
  onSettled(() => {
    const load = () => liveApi.summary(strategy, name).then(setSummary, () => {});
    void load();
    const timer = window.setInterval(load, 30_000);
    return () => window.clearInterval(timer);
  });

  // The sessions to choose from, today's last while the run is up, and the one chosen: the latest unless [day] names one.
  // Each is remembered: every tick brings a new now(), and a chart handed its tapes again lays itself out again.
  const active = createMemo(() => watched.now()?.active ?? false);
  const today = createMemo(() => (active() ? watched.now()!.today.day : undefined));
  const sessions = createMemo(() => [...(watched.outline()?.sessions ?? []).filter(day => day !== today()), ...(today() ? [today()!] : [])]);
  const day = createMemo(() => (props.day === "all" || sessions().includes(props.day ?? "") ? props.day! : (sessions().at(-1) ?? "")));
  const live = createMemo(() => active() && (day() === "all" || day() === today()));

  // Its tape and the two before it, the first of them for the chart's part beneath the sidebar, or every one. Asked
  // for out here: what waits for them below is made afresh when they come.
  const finished = createMemo(() => {
    if (day() === "all") return watched.tapes().then(tapes => tapes.filter(tape => tape.day !== today()));
    const at = sessions().indexOf(day());
    return Promise.all(sessions().slice(Math.max(0, at - 2), at + 1).filter(day => day !== today()).map(watched.tape));
  });
  const tapes = createMemo((): Tape[] => (live() && watched.today() ? [...finished(), watched.today()!] : finished()));

  return (
    <Show
      when={watched.facts() && watched.outline()}
      fallback={watched.error() ? <p class="empty error">{watched.error()}</p> : <div class="desk" aria-busy="true"><p class="desk-wait" role="status">Reading the run's log: a few seconds the first time.</p></div>}
    >
      <Errored fallback={error => <p class="empty error">The session did not load: {String(error())}</p>}>
        <Loading fallback={<div class="desk" aria-busy="true" />}>
          <Desk watched={watched} run={props.run} sessions={sessions()} day={day()} today={today()} tapes={tapes()} live={live()} reading={isPending(() => finished())} summary={summary()} />
        </Loading>
      </Errored>
    </Show>
  );
}

type DeskProps = {
  watched: Watched;
  run: LiveRun;
  sessions: string[];
  day: string; // the session chosen, or "all"
  today?: string; // while the run is up
  tapes: Tape[]; // the sessions charted, oldest first; today's is last while [live]
  live: boolean; // today is in view
  reading: boolean; // another session is on its way
  summary?: Summary;
};

// The sidebar's edge follows the pointer. The page below the chart moves over once it is let go: laid out at every
// step, its chart would be drawn again each time.
function drag(event: PointerEvent) {
  const sash = event.currentTarget as HTMLElement;
  const [desk, content] = [sash.closest<HTMLElement>(".desk")!, sash.closest<HTMLElement>(".content")!];
  sash.setPointerCapture(event.pointerId);
  const move = (e: PointerEvent) => desk.style.setProperty("--dock", `${Math.min(520, Math.max(260, e.clientX + 3))}px`);
  sash.addEventListener("pointermove", move);
  sash.addEventListener(
    "pointerup",
    () => {
      sash.removeEventListener("pointermove", move);
      content.style.setProperty("--dock", desk.style.getPropertyValue("--dock"));
      desk.style.removeProperty("--dock");
    },
    { once: true },
  );
}

function Desk(props: DeskProps) {
  const navigate = useNavigate();
  onSettled(resetFolds);
  let side!: HTMLDivElement;
  let below!: HTMLDivElement;
  const w = props.watched;
  const facts = () => w.facts()!;
  const about = () => w.outline()!.run;
  const live = () => props.live;
  const tapes = () => props.tapes;
  const shown = () => tapes()[tapes().length - 1] as Tape | undefined;

  // The position now; with the run stopped, as its last session closed.
  const close = () => (live() ? undefined : shown()?.close);
  const at = () => (live() ? Infinity : shown()!.span[1]);
  const position = () => (live() ? w.now()?.position : close()?.position) ?? null;
  const series = () => (live() ? w.now()?.series : close()?.series) ?? null;
  const cost = () => position()!.cost ?? position()!.avg_entry;
  const stop = () => closingStop(facts(), at());
  const entries = () => waitingEntries(facts(), at());
  const away = (level: number) => (series() ? `${number(Math.abs(level - series()!.price), 2)} points ${level < series()!.price ? "below" : "above"}` : "no price yet");

  const realised = () => (live() ? facts().ledger : close()?.ledger)?.realised ?? 0;
  const open = () => (position() ? position()!.open_pnl : 0);
  const net = () => (open() === null ? null : realised() + open()!);
  const fees = () => facts().fills.reduce((sum, fill) => sum + (fill.at <= at() ? fill.fees : 0), 0);
  const drawdown = () => {
    const past = props.summary?.equity.filter(([time]) => time <= at()).map(([, value]) => value);
    return past && maxDrawdown([about().capital, ...past, ...(net() === null ? [] : [about().capital + net()!])]);
  };

  const health = createMemo(() => (w.now()?.active ? healthRows(w.now()!.health, about()) : []));
  const trouble = () => {
    if (w.state() === "lost") return ["Live feed lost", "Reload the page to see prices again."];
    const trading = health()[health().length - 1];
    return trading?.sign === -1 ? [`Trading ${trading.value.toLowerCase()}`, trading.note] : undefined;
  };

  const [hidden, setHidden] = makePersisted(createSignal<string[]>([]), { name: "live-hidden" });
  const inView = (time: number) => tapes().some(tape => inDay(time, tape.day));
  const bars = createMemo(() => facts().bars.filter(([end]) => inView(end - 1)));
  const fills = createMemo(() => facts().fills.filter(fill => inView(fill.at)));
  const guides = createMemo(
    (): Guide[] => {
      const named = (title: string, value: number, token: string, line = false) => ({ title, price: value, token, line });
      return [
        ...(position() ? [named("Entry", position()!.avg_entry, "muted", true)] : []),
        ...(stop() ? [named("Stop", stop()!.price, "negative")] : []),
        ...entries().map(order => named(entryName(order.action), order.price, "series-2")),
      ];
    },
    { equals: (a, b) => JSON.stringify(a) === JSON.stringify(b) },
  );

  return (
    <>
      <div class="desk">
        <Fold
          ref={el => (side = el)}
          name="side"
          label="Sidebar"
          class="desk-side"
          line={
            <>
              {positionLabel(position()?.lots ?? 0)}
              <Show when={position()}>{held => <b class={toneOf(held().open_pnl)}>{`Unrealised ${rupees(held().open_pnl)}`}</b>}</Show>
              <b class={toneOf(net())}>{`Net P&L ${rupees(net())}`}</b>
            </>
          }
        >
          <div class="desk-section desk-position">
            <div class="desk-name">
              <strong>{props.run.strategy}</strong>
              <span class={["status", { done: w.now()?.active ?? false }]}>{w.now()?.active ? "Running" : "Stopped"}</span>
            </div>
            <DayPicker sessions={props.sessions} day={props.day} today={props.today} reading={props.reading} onPick={day => navigate(href.live(props.run.strategy, props.run.name, day))} />
            <div>
              <h2>{positionLabel(position()?.lots ?? 0)}</h2>
              <small>{position() ? `${pairLabel(position()!.pair)}, ${Math.abs(position()!.units)} units` : `Front month ${expiryLabel(about().front)}`}</small>
            </div>
            <Show when={position()} fallback={<Levels rows={entries().map(order => [entryName(order.action), price(order.price), `${order.id}, ${away(order.price)}`])} />}>
              {held => (
                <>
                  <Figure label={live() ? "Unrealised P&L" : "Unrealised P&L at the close"} value={rupees(held().open_pnl)} sign={held().open_pnl} note={held().price === null ? "no price yet" : `${points((held().price! - cost()) * Math.sign(held().units))} points from ${price(cost())}`} />
                  <Show when={stop()} fallback={<p class="muted">No stop is working.</p>}>
                    {order => (
                      <Levels
                        rows={[
                          ["Stop", price(order().price), `${order().id}, ${away(order().price)}`],
                          ["P&L if the stop fills", rupees((order().price - cost()) * held().units), "this trade, before fees", (order().price - cost()) * held().units],
                        ]}
                      />
                    )}
                  </Show>
                </>
              )}
            </Show>
          </div>
          <div class="desk-section desk-run">
            <Figure label="Realised P&L" value={rupees(realised())} sign={realised()} note={`after ₹${number(fees(), 0)} fees`} />
            <Figure label="Net P&L" value={rupees(net())} sign={net()} note={net() === null ? "" : `${percent(net()! / about().capital)} since ${dayLabel(props.run.name.slice(0, 10))}`} />
            <Figure label="Max drawdown" value={drawdown() === undefined ? "—" : percent(Math.abs(drawdown()!))} sign={drawdown() ?? null} note="of equity, from its peak" />
          </div>
          <div class="desk-sash" onPointerDown={drag} title="Drag to resize" />
        </Fold>
        <div class="desk-foot">
          <Fold
            name="status"
            label="Status"
            class="desk-strip"
            held={health().some(row => row.sign === -1)}
            line={health().length ? <span class="status done">{`Trading ${health()[health().length - 1].value.toLowerCase()}`}</span> : marketLine(clockNow()).split(",")[0]}
          >
            <For each={health().slice(1)} fallback={<span>{marketLine(clockNow())}</span>}>
              {row => (
                <span class={{ status: row.sign !== null, done: row.sign === 1, failed: row.sign === -1 }} title={row.note}>
                  {row.label} <b>{row.value}</b>
                </span>
              )}
            </For>
          </Fold>
        </div>
        <button class="glass desk-more" type="button" aria-label="Go below the chart" title="Events, daily P&L and fills" onClick={() => below.scrollIntoView({ block: "start" })}>
          {icon("chevron-down")}
        </button>
        <LiveChart
          tapes={tapes()}
          bars={bars()}
          facts={facts()}
          fills={fills()}
          hours={about().session}
          live={live()}
          subscribe={w.subscribe}
          hidden={hidden()}
          onToggle={names => setHidden(current => toggled(current, names))}
          guides={guides()}
          spread={props.day === "all" ? Infinity : 2}
          beside={folded().side ? undefined : side}
          price={price(series()?.price ?? null)}
          priceNote={live() ? undefined : "at the close"}
          notice={
            <div class="desk-alarm" role="status">
              <Show when={trouble()}>
                {alarm => (
                  <p class="glass">
                    <strong>{alarm()[0]}</strong> {alarm()[1]}
                  </p>
                )}
              </Show>
            </div>
          }
        />
      </div>
      <div class="page wide desk-below" ref={below}>
        <div class="grid-2">
          <Events tape={shown()} title={live() ? "Today" : shown() ? dayLabel(shown()!.day) : "Last session"} facts={facts()} stops={stopLine(facts())} />
          <Show when={props.summary}>{summary => <DailyPnl summary={summary()} day={props.day} href={day => href.live(props.run.strategy, props.run.name, day)} />}</Show>
        </div>
        <Show when={props.summary}>{summary => <RunSummary summary={summary()} />}</Show>
      </div>
    </>
  );
}

// Which session the page shows: a step back or forward, or any of them, or all in one chart.
function DayPicker(props: { sessions: string[]; day: string; today?: string; reading: boolean; onPick: (day: string | undefined) => void }) {
  const at = () => props.sessions.indexOf(props.day);
  const pick = (day: string) => props.onPick(day === props.sessions.at(-1) ? undefined : day); // the latest needs no naming
  return (
    <div class="day-picker" aria-busy={props.reading ? "true" : "false"}>
      <button class="button small" type="button" aria-label="Previous session" disabled={at() <= 0} onClick={() => pick(props.sessions[at() - 1])}>
        ‹
      </button>
      <select class="input small" aria-label="Session" value={props.day} onChange={event => pick(event.currentTarget.value)}>
        <For each={[...props.sessions].reverse()}>{day => <option value={day}>{day === props.today ? `Today, ${dayLabel(day)}` : dayLabel(day)}</option>}</For>
        <option value="all">All sessions</option>
      </select>
      <button class="button small" type="button" aria-label="Next session" disabled={at() < 0 || at() >= props.sessions.length - 1} onClick={() => pick(props.sessions[at() + 1])}>
        ›
      </button>
    </div>
  );
}

const entryName = (action: string) => (action === "Enter_long" ? "Buy entry" : "Sell entry");

function Figure(props: { label: string; value: string; note: string; sign: number | null }) {
  return (
    <div class="desk-figure">
      <span>{props.label}</span>
      <b class={toneOf(props.sign)}>{props.value}</b>
      <small>{props.note}</small>
    </div>
  );
}

// Named prices or amounts, each with a line of detail.
function Levels(props: { rows: [label: string, value: string, note: string, sign?: number][] }) {
  return (
    <dl class="desk-levels">
      <For each={props.rows}>
        {([label, value, note, sign]) => (
          <div>
            <dt>{label}</dt>
            <dd class={toneOf(sign)}>{value}</dd>
            <dd>{note}</dd>
          </div>
        )}
      </For>
    </dl>
  );
}

// The session's fills, stop moves and pauses, newest first.
function Events(props: { tape: Tape | undefined; title: string; facts: Facts; stops: Span[] }) {
  const events = createMemo(() => {
    const tape = props.tape;
    if (!tape) return [];
    const inSession = (time: number) => inDay(time, tape.day) && time <= tape.span[1];
    const moved = props.stops.filter(([from, , value], i) => inSession(from) && props.stops[i - 1]?.[1] === from && props.stops[i - 1][2] !== value && holding(props.facts.position, from) === holding(props.facts.position, from - 1));
    return [
      ...props.facts.fills.filter(fill => inSession(fill.at)).map(fill => ({
        at: fill.at,
        text: `${fill.side === "buy" ? "Bought" : "Sold"} ${number(fill.lots, 0)} lot${fill.lots === 1 ? "" : "s"} at ${price(fill.price)}`,
        note: `${fill.id}${fill.roll ? ", rollover" : ""}, slippage ${points(-fill.slip)} points`,
      })),
      ...moved.map(([from, , value]) => ({ at: from, text: `Stop moved to ${price(value)}`, note: "" })),
      ...props.facts.alerts.filter(alert => inSession(alert.at)).map(alert => ({ at: alert.at, text: alert.text[0].toUpperCase() + alert.text.slice(1), note: "" })),
    ]
      .sort((a, b) => b.at - a.at)
      .slice(0, 12);
  });
  return (
    <Panel
      title={props.title}
      action={
        <button class="button small" type="button" aria-pressed={alertsOn() ? "true" : "false"} title="A chime and a notification when trading pauses or resumes" onClick={() => void toggleAlerts()}>
          {alertsOn() ? "Alerts on" : "Turn on alerts"}
        </button>
      }
    >
      <Show when={events().length} fallback={<p class="muted">Nothing yet.</p>}>
        <ol class="events">
          <For each={events()}>
            {event => (
              <li>
                <time>{clock(event.at).slice(0, 5)}</time>
                <span>
                  {event.text}
                  <Show when={event.note}>
                    <small>{event.note}</small>
                  </Show>
                </span>
              </li>
            )}
          </For>
        </ol>
      </Show>
    </Panel>
  );
}

// What each session made, open positions included, newest first; a day shows its session.
function DailyPnl(props: { summary: Summary; day: string; href: (day: string) => string }) {
  const largest = () => Math.max(1, ...props.summary.days.map(day => Math.abs(day.pnl)));
  return (
    <Panel title="Daily P&L" hint="open positions included">
      <ul class="daily">
        <For each={[...props.summary.days].reverse()}>
          {day => (
            <li class={tone(Math.sign(day.pnl))}>
              <a href={props.href(day.day)} aria-current={day.day === props.day ? "date" : undefined}>
                {dayLabel(day.day)}
              </a>
              <i style={{ "--share": Math.abs(day.pnl) / largest() }} />
              <small>{`${day.fills} fill${day.fills === 1 ? "" : "s"}, ₹${number(day.fees, 0)} fees`}</small>
              <b>{rupees(day.pnl)}</b>
            </li>
          )}
        </For>
      </ul>
    </Panel>
  );
}
