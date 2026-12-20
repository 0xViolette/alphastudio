import type { ChartOptions, DeepPartial } from "lightweight-charts";

export function token(name: string): string;
export function alpha(hex: string, opacity: number): string;
export function seriesToken(index: number): string;
export function seriesColor(index: number): string;
export function numberFormat(digits: number): { type: "custom"; minMove: number; formatter: (value: number) => string };
export function areaColors(hex: string): { lineColor: string; topColor: string; bottomColor: string };
export function candleColors(): { upColor: string; downColor: string; wickUpColor: string; wickDownColor: string };
export function chartOptions(overrides?: DeepPartial<ChartOptions>): DeepPartial<ChartOptions>;
