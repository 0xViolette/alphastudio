import type { IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesPrimitive, Logical, SeriesAttachedParameter, Time } from "lightweight-charts";

type Target = Parameters<IPrimitivePaneRenderer["draw"]>[0];

// A stretch of the time axis to shade, in bar indices (see slots.ts `logicalOf`).
export type Shade = { from: number; to: number; color: string };
// Where a day begins, at the left edge of its first bar.
export type Divider = { at: number; label: string };

// Shaded stretches (gaps, the warmup) and day dividers behind a pane's series. One per pane: each draws
// in the pane of the series it is attached to; [labelled] puts each day's name at the bottom.
export class Bands implements ISeriesPrimitive<Time> {
  private shades: Shade[] = [];
  private dividers: Divider[] = [];
  private chart?: SeriesAttachedParameter<Time>["chart"];
  private request?: () => void;
  private readonly view: IPrimitivePaneView;

  constructor(private readonly style: { line: string; text: string; font: string; labelled: boolean }) {
    const renderer: IPrimitivePaneRenderer = { draw: () => {}, drawBackground: target => this.draw(target) };
    this.view = { zOrder: () => "bottom", renderer: () => renderer };
  }

  attached({ chart, requestUpdate }: SeriesAttachedParameter<Time>) {
    this.chart = chart;
    this.request = requestUpdate;
  }

  detached() {
    this.chart = this.request = undefined;
  }

  set(shades: Shade[], dividers: Divider[]) {
    this.shades = shades;
    this.dividers = dividers;
    this.request?.();
  }

  paneViews() {
    return [this.view];
  }

  // The pane as a whole is what the pointer is over: the chart then neither searches its lines for the nearest one
  // at every move nor draws the pane again each time that one changes.
  hitTest() {
    return { externalId: "pane", zOrder: "top" as const };
  }

  private draw(target: Target) {
    const scale = this.chart?.timeScale();
    if (!scale) return;
    target.useBitmapCoordinateSpace(({ context, bitmapSize, horizontalPixelRatio: across, verticalPixelRatio: down }) => {
      // the time scale places whole bar indices only: a fraction falls between its neighbours
      const x = (logical: number) => {
        const whole = Math.floor(logical);
        const left = scale.logicalToCoordinate(whole as Logical);
        const right = scale.logicalToCoordinate((whole + 1) as Logical);
        return left === null || right === null ? null : left + (logical - whole) * (right - left);
      };
      for (const shade of this.shades) {
        const from = x(shade.from);
        const to = x(shade.to);
        if (from === null || to === null) continue;
        context.fillStyle = shade.color;
        context.fillRect(Math.round(from * across), 0, Math.max(1, Math.round((to - from) * across)), bitmapSize.height);
      }
      context.font = `${Math.round(10 * down)}px ${this.style.font}`;
      context.textBaseline = "bottom";
      let free = -Infinity; // where the last label ended: a day's name that would overlap it is left out
      for (const divider of this.dividers) {
        const at = x(divider.at);
        if (at === null) continue;
        context.fillStyle = this.style.line;
        context.fillRect(Math.round(at * across), 0, Math.max(1, Math.round(across)), bitmapSize.height);
        const left = Math.round((at + 4) * across);
        if (!this.style.labelled || left < free) continue;
        context.fillStyle = this.style.text;
        context.fillText(divider.label, left, bitmapSize.height - Math.round(4 * down));
        free = left + context.measureText(divider.label).width + Math.round(8 * across);
      }
    });
  }
}
