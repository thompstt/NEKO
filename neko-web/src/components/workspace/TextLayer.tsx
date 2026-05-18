import { Text } from "react-konva";
import type { TranslatedText } from "../../api/types";
import { useEditorStore } from "../../stores/editorStore";
import { fitFontSize } from "./fitText";

interface Props {
  translations: TranslatedText[];
  imageWidth: number;
  imageHeight: number;
  onSelect: (index: number) => void;
}

export default function TextLayer({ translations, imageWidth, imageHeight, onSelect }: Props) {
  const overrides = useEditorStore((s) => s.overrides);

  return (
    <>
      {translations.map((t, i) => {
        const override = overrides[i];
        const text = override?.text ?? t.translatedText ?? "";
        if (!text.trim()) return null;

        const region = t.original.region;
        const [x0, y0, x1, y1] = region.boundingBox;

        const isNormalized = x1 <= 1.0 && y1 <= 1.0;
        const sx = isNormalized ? imageWidth : 1;
        const sy = isNormalized ? imageHeight : 1;

        const px = (x0 + (override?.offsetX ?? 0)) * sx;
        const py = (y0 + (override?.offsetY ?? 0)) * sy;
        const pw = (x1 - x0) * sx;
        const ph = (y1 - y0) * sy;

        const fontFamily = override?.fontFamily ?? "Comic Neue";
        const fontStyle = override?.fontWeight ?? "normal";
        const fill = override?.fontColor ?? "#000000";
        const stroke = override?.strokeColor ?? "#ffffff";
        const align = override?.alignment ?? "center";

        // Mirrors the server-side fit in neko/providers/rendering/_layout.py.
        const isVertical = region.fontHints?.direction === "vertical";
        const lineHeight = override?.lineSpacing
          ?? (isVertical ? 1.1 : region.fontHints?.lineSpacing ?? 1.1);

        const pad = Math.max(2, Math.min(pw, ph) * 0.05);
        const innerW = Math.max(1, pw - pad * 2);
        const innerH = Math.max(1, ph - pad * 2);
        const ceiling = !isVertical && region.fontHints?.fontSize
          ? region.fontHints.fontSize * 0.7
          : ph * 0.35;
        const fontSize = override?.fontSize
          ?? fitFontSize(text, innerW, innerH, fontFamily, lineHeight, ceiling);

        // Logical "visible halo width" the user enters in the panel. PIL's
        // stroke_width on the server is naturally outside-only, so this value
        // == visible halo there. Konva's stroke is centered on the glyph edge
        // and fillAfterStrokeEnabled covers the inner half, so we need to
        // double the value passed to Konva for the visible halo to match.
        const logicalStrokeWidth = override?.strokeWidth ?? Math.max(1, fontSize * 0.08);
        const konvaStrokeWidth = logicalStrokeWidth * 2;

        return (
          <Text
            key={i}
            x={px + pad}
            y={py + pad}
            width={pw - pad * 2}
            height={ph - pad * 2}
            text={text}
            fontFamily={fontFamily}
            fontSize={fontSize}
            fontStyle={fontStyle}
            fill={fill}
            stroke={stroke}
            strokeWidth={konvaStrokeWidth}
            fillAfterStrokeEnabled
            align={align}
            verticalAlign="middle"
            lineHeight={lineHeight}
            wrap="word"
            ellipsis={false}
            onClick={() => onSelect(i)}
            onTap={() => onSelect(i)}
          />
        );
      })}
    </>
  );
}
