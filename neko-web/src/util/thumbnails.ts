/** Generate a 200px-wide JPEG thumbnail Blob from an image File. */
export function makeThumbnail(file: File): Promise<Blob> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement("canvas");
      const scale = 200 / img.width;
      canvas.width = 200;
      canvas.height = img.height * scale;
      canvas.getContext("2d")!.drawImage(img, 0, 0, canvas.width, canvas.height);
      canvas.toBlob(
        (b) => (b ? resolve(b) : reject(new Error("canvas.toBlob returned null"))),
        "image/jpeg",
        0.7,
      );
    };
    img.onerror = () => reject(new Error("image decode failed"));
    img.src = URL.createObjectURL(file);
  });
}
