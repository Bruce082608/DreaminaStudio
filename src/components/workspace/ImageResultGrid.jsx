import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';

import { imageGridLayout } from '../../utils/imageGrid';

const GAP_PX = 10;

function contentSize(node) {
  const style = window.getComputedStyle(node);
  const horizontal = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
  const vertical = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
  return {
    width: Math.max(node.clientWidth - (horizontal || 0), 0),
    height: Math.max(node.clientHeight - (vertical || 0), 0),
  };
}

/**
 * The image results stage: lays ``count`` tiles out in the columns that make
 * them largest for the current stage size, centred both ways. ``children``
 * are the tiles; ``overlay`` (e.g. the generating spinner) sits centred on top.
 */
export default function ImageResultGrid({ count, aspect, ratio, overlay = null, children }) {
  const stageRef = useRef(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const measure = useCallback(() => {
    const node = stageRef.current;
    if (!node) return;
    const next = contentSize(node);
    setSize((current) => (
      Math.abs(current.width - next.width) < 1 && Math.abs(current.height - next.height) < 1 ? current : next
    ));
  }, []);
  // Measure before paint whenever the tiles change, then follow resizes.
  useLayoutEffect(measure, [measure, count, aspect]);
  useEffect(() => {
    const node = stageRef.current;
    if (!node) return undefined;
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
    observer?.observe(node);
    window.addEventListener('resize', measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [measure]);
  const { columns, rows, tileWidth } = imageGridLayout(count, aspect, size.width, size.height, GAP_PX);
  return (
    <div
      className="single-image-results"
      data-count={count}
      ref={stageRef}
      style={{
        '--image-columns': columns,
        '--image-rows': rows,
        '--image-gap': `${GAP_PX}px`,
        ...(tileWidth > 0 ? { '--image-tile-width': `${tileWidth}px` } : {}),
        '--result-aspect': aspect,
        '--result-ratio': ratio,
      }}
    >
      {children}
      {overlay ? <div className="single-image-overlay">{overlay}</div> : null}
    </div>
  );
}
