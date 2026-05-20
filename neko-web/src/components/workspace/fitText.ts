const MIN_FONT_SIZE = 8;

let _ctx: CanvasRenderingContext2D | null = null;
function ctx(): CanvasRenderingContext2D {
  if (_ctx) return _ctx;
  const c = document.createElement("canvas").getContext("2d");
  if (!c) throw new Error("canvas 2d context unavailable");
  _ctx = c;
  return _ctx;
}

function wrap(text: string, fontFamily: string, size: number, maxW: number): string[] {
  const c = ctx();
  c.font = `${size}px ${fontFamily}`;
  const words = text.split(/\s+/).filter(Boolean);
  if (words.length === 0) return [];
  const lines: string[] = [];
  let cur = words[0];
  for (let i = 1; i < words.length; i++) {
    const trial = `${cur} ${words[i]}`;
    if (c.measureText(trial).width <= maxW) cur = trial;
    else {
      lines.push(cur);
      cur = words[i];
    }
  }
  lines.push(cur);
  return lines;
}

const cache = new Map<string, number>();
const MAX_CACHE = 1000;

export function fitFontSize(
  text: string,
  innerW: number,
  innerH: number,
  fontFamily: string,
  lineHeight: number,
  ceiling: number,
): number {
  const key = `${fontFamily}|${lineHeight}|${ceiling}|${innerW}|${innerH}|${text}`;
  const cached = cache.get(key);
  if (cached !== undefined) return cached;

  const c = ctx();
  let lo = MIN_FONT_SIZE;
  let hi = Math.max(MIN_FONT_SIZE, Math.floor(ceiling));
  let best = MIN_FONT_SIZE;
  while (lo <= hi) {
    const size = Math.floor((lo + hi) / 2);
    const lines = wrap(text, fontFamily, size, innerW);
    const totalH = lines.length * size * lineHeight;
    c.font = `${size}px ${fontFamily}`;
    let maxW = 0;
    for (const line of lines) {
      const w = c.measureText(line).width;
      if (w > maxW) maxW = w;
    }
    if (maxW <= innerW && totalH <= innerH) {
      best = size;
      lo = size + 1;
    } else {
      hi = size - 1;
    }
  }

  if (cache.size >= MAX_CACHE) cache.clear();
  cache.set(key, best);
  return best;
}
