import { describe, it, expect } from "vitest";
import { fromApi, toApi } from "../caseConvert";

describe("fromApi (snake_case -> camelCase)", () => {
  it("converts flat object keys", () => {
    expect(fromApi({ page_id: "abc", created_at: "2025-01-01" })).toEqual({
      pageId: "abc",
      createdAt: "2025-01-01",
    });
  });

  it("converts nested objects", () => {
    expect(fromApi({ font_hints: { text_color: [0, 0, 0] } })).toEqual({
      fontHints: { textColor: [0, 0, 0] },
    });
  });

  it("converts arrays of objects", () => {
    expect(fromApi([{ region_type: "bubble" }])).toEqual([
      { regionType: "bubble" },
    ]);
  });

  it("passes through primitives", () => {
    expect(fromApi(42)).toBe(42);
    expect(fromApi("hello")).toBe("hello");
    expect(fromApi(null)).toBe(null);
  });
});

describe("toApi (camelCase -> snake_case)", () => {
  it("converts flat object keys", () => {
    expect(toApi({ pageId: "abc", createdAt: "2025-01-01" })).toEqual({
      page_id: "abc",
      created_at: "2025-01-01",
    });
  });

  it("converts nested objects", () => {
    expect(toApi({ fontHints: { textColor: [0, 0, 0] } })).toEqual({
      font_hints: { text_color: [0, 0, 0] },
    });
  });
});
