import { Text } from "react-konva";
import type { TranslatedText } from "../../api/types";
import { useEditorStore } from "../../stores/editorStore";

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
        const fontSize = override?.fontSize ?? (region.fontHints?.fontSize
          ? Math.round(region.fontHints.fontSize * 0.7)
          : 14);
        const fontStyle = override?.fontWeight ?? "normal";
        const fill = override?.fontColor ?? (region.fontHints
          ? `rgb(${region.fontHints.textColor.join(",")})`
          : "#000000");
        const align = override?.alignment ?? "center";
        const lineHeight = override?.lineSpacing ?? region.fontHints?.lineSpacing ?? 1.1;

        const pad = Math.max(2, Math.min(pw, ph) * 0.05);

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
