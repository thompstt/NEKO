import { describe, it, expect, vi, beforeEach } from "vitest";
import { makeThumbnail } from "../thumbnails";

describe("makeThumbnail", () => {
  beforeEach(() => {
    // jsdom lacks canvas + Image decode; stub the bits makeThumbnail touches.
    vi.stubGlobal("URL", {
      createObjectURL: vi.fn(() => "blob:fake"),
      revokeObjectURL: vi.fn(),
    });
  });

  it("resolves to a Blob using a 200px-wide canvas", async () => {
    const fakeBlob = new Blob(["x"], { type: "image/jpeg" });
    const ctx = { drawImage: vi.fn() };
    const canvas = {
      width: 0,
      height: 0,
      getContext: vi.fn(() => ctx),
      toBlob: (cb: (b: Blob | null) => void) => cb(fakeBlob),
    };
    vi.spyOn(document, "createElement").mockReturnValue(canvas as unknown as HTMLCanvasElement);

    // Drive the Image onload synchronously.
    class FakeImage {
      width = 400;
      height = 600;
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      set src(_v: string) { this.onload?.(); }
    }
    vi.stubGlobal("Image", FakeImage);

    const blob = await makeThumbnail(new File(["data"], "p.jpg", { type: "image/jpeg" }));
    expect(blob).toBe(fakeBlob);
    expect(canvas.width).toBe(200);
    expect(canvas.height).toBe(300); // 600 * (200/400)
  });
});
