/**
 * Pixel size of the largest box with the given aspect ratio ("16:9") that
 * fits inside maxWidth × maxHeight. Used to draw small ratio glyphs.
 */
export function ratioBox(ratio, maxWidth, maxHeight) {
  const [rawWidth, rawHeight] = String(ratio || '').split(':').map(Number);
  const width = rawWidth > 0 ? rawWidth : 1;
  const height = rawHeight > 0 ? rawHeight : 1;
  const scale = Math.min(maxWidth / width, maxHeight / height);
  return { width: Math.max(Math.round(width * scale), 4), height: Math.max(Math.round(height * scale), 4) };
}
