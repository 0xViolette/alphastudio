// Every 2D canvas is drawn by the processor rather than the graphics chip. A chart keeps two canvases for each pane
// and scale, and redraws most of them at each move of the pointer: on the graphics chip each costs about a
// millisecond of fixed work a frame, which held a drag or a hover to 25–50 frames a second, against 47–60 here.
// The glass library reads its lens maps back from a canvas, which wants the same. Imported first, before any canvas.
const getContext = HTMLCanvasElement.prototype.getContext;
HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, type: string, options?: object) {
  return getContext.call(this, type, type === "2d" ? { ...options, willReadFrequently: true } : options);
} as typeof getContext;
