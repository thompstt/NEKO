import { describe, it, expect } from "vitest";
import { projectRegion } from "../projection";
import type { TextRegion } from "../../../api/types";

const baseRegion = (bbox: [number, number, number, number]): TextRegion => ({
  boundingBox: bbox,
  contourPoints: [],
  regionType: "bubble",
  blockType: "text",
  confidence: 0.9,
  fontHints: null,
});

describe("projectRegion", () => {
  it("projects normalized coords using image dimensions", () => {
    const region = baseRegion([0.1, 0.2, 0.5, 0.4]);
    const rect = projectRegion(region, 1000, 1500, 1, { x: 0, y: 0 });
    expect(rect.left).toBe(100);
    expect(rect.top).toBe(300);
    expect(rect.width).toBe(400);
    expect(rect.height).toBe(300);
  });

  it("projects absolute pixel coords without scaling them by image size", () => {
    const region = baseRegion([100, 200, 300, 400]);
    const rect = projectRegion(region, 800, 1200, 1, { x: 0, y: 0 });
    expect(rect.left).toBe(100);
    expect(rect.top).toBe(200);
    expect(rect.width).toBe(200);
    expect(rect.height).toBe(200);
  });

  it("applies stage scale and position", () => {
    const region = baseRegion([100, 200, 300, 400]);
    const rect = projectRegion(region, 800, 1200, 2, { x: 50, y: 75 });
    expect(rect.left).toBe(250);   // 100 * 2 + 50
    expect(rect.top).toBe(475);    // 200 * 2 + 75
    expect(rect.width).toBe(400);  // (300 - 100) * 2
    expect(rect.height).toBe(400); // (400 - 200) * 2
  });
});
