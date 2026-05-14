export interface FontEntry {
  family: string;
  file: string;
  label: string;
}

export const FONTS: FontEntry[] = [
  { family: "Bangers", file: "/fonts/Bangers-Regular.ttf", label: "Bangers" },
  { family: "Comic Neue", file: "/fonts/ComicNeue-Regular.ttf", label: "Comic Neue" },
  { family: "Patrick Hand", file: "/fonts/PatrickHand-Regular.ttf", label: "Patrick Hand" },
  { family: "Permanent Marker", file: "/fonts/PermanentMarker-Regular.ttf", label: "Permanent Marker" },
  { family: "Architects Daughter", file: "/fonts/ArchitectsDaughter-Regular.ttf", label: "Architects Daughter" },
  { family: "Caveat", file: "/fonts/Caveat-Regular.ttf", label: "Caveat" },
  { family: "Indie Flower", file: "/fonts/IndieFlower-Regular.ttf", label: "Indie Flower" },
  { family: "Shadows Into Light", file: "/fonts/ShadowsIntoLight.ttf", label: "Shadows Into Light" },
  { family: "Special Elite", file: "/fonts/SpecialElite-Regular.ttf", label: "Special Elite" },
  { family: "Russo One", file: "/fonts/RussoOne-Regular.ttf", label: "Russo One" },
];

const loaded = new Set<string>();

export async function loadFont(entry: FontEntry): Promise<void> {
  if (loaded.has(entry.family)) return;
  const face = new FontFace(entry.family, `url(${entry.file})`);
  await face.load();
  document.fonts.add(face);
  loaded.add(entry.family);
}

export async function loadAllFonts(): Promise<void> {
  await Promise.all(FONTS.map(loadFont));
}

export const DEFAULT_FONT = "Comic Neue";
