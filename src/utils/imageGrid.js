/**
 * Layout for a run's image results inside the fixed-size result stage.
 *
 * Every tile has the run's aspect ratio, so the column count that gives the
 * largest tiles depends on the stage size: four landscape images fit best as
 * 2 × 2, four portrait ones side by side.
 */

/** Width / height of a ratio such as "16:9"; custom sizes use width and height. */
export function resultAspect(ratio, width, height) {
  const [rawWidth, rawHeight] = String(ratio || '').split(':').map(Number);
  if (rawWidth > 0 && rawHeight > 0) return rawWidth / rawHeight;
  if (Number(width) > 0 && Number(height) > 0) return Number(width) / Number(height);
  return 1;
}

/**
 * Columns, rows and tile width (px, 0 when the stage is not measured yet) that
 * make ``count`` tiles of ``aspect`` as large as possible.
 */
export function imageGridLayout(count, aspect, stageWidth, stageHeight, gap = 0) {
  const total = Math.max(1, Math.floor(Number(count) || 1));
  const ratio = aspect > 0 ? aspect : 1;
  if (!(stageWidth > 0 && stageHeight > 0)) {
    const columns = Math.ceil(Math.sqrt(total));
    return { columns, rows: Math.ceil(total / columns), tileWidth: 0 };
  }
  let best = { columns: 1, rows: total, tileWidth: -1 };
  for (let columns = 1; columns <= total; columns += 1) {
    const rows = Math.ceil(total / columns);
    const cellWidth = (stageWidth - gap * (columns - 1)) / columns;
    const cellHeight = (stageHeight - gap * (rows - 1)) / rows;
    const tileWidth = Math.min(cellWidth, cellHeight * ratio);
    // Ties keep fewer columns; an extra column only helps when tiles grow.
    if (tileWidth > best.tileWidth + 0.5) best = { columns, rows, tileWidth };
  }
  return { columns: best.columns, rows: best.rows, tileWidth: Math.max(Math.floor(best.tileWidth), 0) };
}
