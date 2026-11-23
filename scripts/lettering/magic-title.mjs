// Hand-drawn lettering for the login title "诺亚的魔法", in a connected quill-pen style (连笔).
//
// No font is involved. Each character is a handful of continuous pen paths; every control point is
// [x, y, pressure] on a 100 × 100 grid. Low pressure (≈0.1–0.3) draws the hairline links between
// strokes, ~1 a normal stroke, >1.2 an ink wedge; paths taper to needle points where pressure → 0.
// A repeated point makes a sharp turn; otherwise the path flows through its points (Catmull-Rom).
// The pen is a slightly angled flat nib, so strokes moving across it swell a little.
// Output: src/assets/magic-title.svg — re-run with `node scripts/lettering/magic-title.mjs`.

import { writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const OUT = resolve(dirname(fileURLToPath(import.meta.url)), '../../src/assets/magic-title.svg');

// Palette: plum-black ink shading to deep violet, accents running pink → purple, pastel outline.
const INK = 'url(#ink)';
const ACCENT = 'url(#accent)';
const PINK = '#ff5fae';
const PURPLE = '#9a46f0';
const OUTLINE = '#f2c4ef';
const NIB_ANGLE = (-20 * Math.PI) / 180;
const NIB = [Math.cos(NIB_ANGLE), Math.sin(NIB_ANGLE)];
const HAIR = 1.65; // half-width while moving along the nib
const BODY = 3.7; // extra half-width while moving across the nib

const fmt = (n) => (Math.round(n * 10) / 10).toString();

/* ---------- pen geometry ---------- */

/** Catmull-Rom through [x, y, p] points; p is interpolated alongside x and y. */
function sample(pts, n = 14) {
  if (pts.length === 1) return [pts[0]];
  const P = [pts[0], ...pts, pts[pts.length - 1]];
  const out = [];
  for (let i = 1; i < P.length - 2; i += 1) {
    const [p0, p1, p2, p3] = [P[i - 1], P[i], P[i + 1], P[i + 2]];
    const steps = Math.max(2, Math.round(n * Math.min(1, Math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / 18)));
    for (let s = 0; s < steps; s += 1) {
      const t = s / steps;
      const t2 = t * t;
      const t3 = t2 * t;
      const xy = [0, 1].map((k) => 0.5 * (2 * p1[k] + (-p0[k] + p2[k]) * t
        + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2
        + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3));
      out.push([xy[0], xy[1], p1[2] + (p2[2] - p1[2]) * t]);
    }
  }
  out.push(pts[pts.length - 1]);
  // Drop zero-length steps (from repeated corner points) so tangents stay defined.
  return out.filter((q, i) => i === 0 || Math.hypot(q[0] - out[i - 1][0], q[1] - out[i - 1][1]) > 0.05);
}

/** Outline of one pen path, with round ink caps at both ends. */
function pen(points, scale = 1) {
  // Interior points never thin below a visible hairline; only the two ends may taper to a needle.
  const s = sample(points.map(([x, y, p], i) => [x, y, i === 0 || i === points.length - 1 ? p : Math.max(p, 0.3)]));
  const frames = s.map((q, i) => {
    const a = s[Math.max(0, i - 1)];
    const b = s[Math.min(s.length - 1, i + 1)];
    const d = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    const dx = (b[0] - a[0]) / d;
    const dy = (b[1] - a[1]) / d;
    const across = Math.abs(dx * NIB[1] - dy * NIB[0]);
    return { p: q, dx, dy, w: (HAIR + BODY * across) * q[2] * scale };
  });
  const left = frames.map(({ p, dx, dy, w }) => [p[0] - dy * w, p[1] + dx * w]);
  const right = frames.map(({ p, dx, dy, w }) => [p[0] + dy * w, p[1] - dx * w]);
  const cap = ({ p, dx, dy, w }, dir) => {
    const pts = [];
    for (let k = 1; k < 7; k += 1) {
      const a = (k / 7) * Math.PI;
      pts.push([p[0] + (-dy * Math.cos(a) + dx * Math.sin(a) * dir) * w, p[1] + (dx * Math.cos(a) + dy * Math.sin(a) * dir) * w]);
    }
    return pts;
  };
  return [[...left, ...cap(frames[frames.length - 1], 1), ...right.reverse(), ...cap(frames[0], -1).reverse()]];
}

const local = (origin, angle, pts) => pts.map(([u, v]) => [
  origin[0] + u * Math.cos(angle) - v * Math.sin(angle),
  origin[1] + u * Math.sin(angle) + v * Math.cos(angle),
]);
function ellipse(cx, cy, rx, ry, rot = 0, n = 14) {
  return local([cx, cy], rot, Array.from({ length: n }, (_, i) => {
    const t = (i / n) * Math.PI * 2;
    return [rx * Math.cos(t), ry * Math.sin(t)];
  }));
}

/** Marks a path to be inked in the pink → purple accent. */
const R = (shapes) => ({ red: true, shapes });

/* ---------- the five characters ---------- */

const GLYPHS = {
  诺: [
    // 讠: the dot runs on a hairline into the turning stroke, which flicks up to the right.
    pen([[12, 8, 0.3], [16, 14, 1.25], [19, 21, 0.8], [13, 30, 0.12], [7, 38, 0.35], [14, 36.5, 0.6], [21, 37, 1], [21, 37, 1], [19.5, 58, 1], [18, 80, 1.15], [18, 80, 1.15], [31, 64, 0.04]]),
    // 艹: long crossbar, then the two short strokes linked by a hairline "v".
    pen([[34, 24, 0.3], [62, 19, 0.75], [98, 18, 0.2]]),
    pen([[49, 6, 1.2], [51, 18, 0.9], [53, 30, 0.15], [64, 17, 0.1], [77, 7, 0.55], [77, 7, 0.55], [76, 19, 1.05], [73, 31, 0.04]]),
    // 右: crossbar, the long red sweep, and 口 drawn in one loop.
    pen([[37, 47, 0.3], [68, 42, 0.7], [96, 41, 0.2]]),
    R(pen([[69, 27, 1.6], [66, 48, 1.15], [56, 70, 0.8], [38, 88, 0.4], [18, 100, 0.15], [6, 102, 0.02]])),
    pen([[51, 58, 1.5], [52.5, 76, 0.95], [51, 95, 0.05]]),
    pen([[52, 60, 0.3], [70, 57.5, 0.6], [87, 57, 1], [87, 57, 1], [85.5, 76, 1], [84, 90, 0.7], [84, 90, 0.7], [68, 90.5, 0.5], [53, 89, 0.1]]),
  ],
  亚: [
    pen([[12, 20, 0.3], [50, 13.5, 0.8], [88, 15, 0.2]]),
    pen([[37, 15, 1.6], [39, 50, 0.95], [37.5, 82, 0.05]]),
    pen([[63, 15, 1.6], [61, 50, 0.95], [63, 82, 0.05]]),
    // Left dot and right sweep, linked across the middle by a long hairline.
    pen([[19, 37, 0.3], [25, 49, 1.3], [29, 60, 0.35], [50, 52, 0.08], [72, 44, 0.12], [83, 38, 0.6], [83, 38, 0.6], [79, 52, 0.9], [69, 64, 0.04]]),
    // Base stroke with hairline flourishes curling off both ends.
    pen([[-6, 74, 0.03], [-2, 84, 0.3], [6, 87, 0.5], [30, 84, 0.85], [64, 82, 0.9], [96, 78, 0.5], [106, 70, 0.3], [102, 63, 0.02]]),
  ],
  的: [
    // 白: the top flick runs into the box; the two inner bars zig-zag as one stroke.
    pen([[26, 3, 1.25], [22, 13, 0.7], [16, 22, 0.12], [13, 25, 0.3]]),
    pen([[11, 25, 1.5], [12.5, 56, 0.95], [12, 89, 0.05]]),
    pen([[12, 26, 0.3], [26, 24, 0.6], [38, 24, 1], [38, 24, 1], [37.5, 56, 1], [36.5, 87, 0.35]]),
    pen([[14, 55, 0.3], [36, 53.5, 0.6], [24, 69, 0.1], [14, 84, 0.3], [37, 82.5, 0.55]]),
    // 勺: sweep, then the turning stroke ends in a curled red hook.
    pen([[63, 3, 1.3], [57, 20, 0.85], [47, 37, 0.06]]),
    pen([[55, 26, 0.3], [75, 23.5, 0.6], [90, 22, 1.05], [90, 22, 1.05], [89.5, 50, 1], [88, 76, 0.9]]),
    R(pen([[88, 74, 0.9], [87, 90, 0.8], [80, 99, 0.55], [68, 96, 0.35], [64, 86, 0.3], [70, 79, 0.15], [76, 82, 0.02]])),
    pen([[57, 45, 0.3], [63, 54, 1.4], [67, 64, 0.3]]),
  ],
  魔: [
    pen([[51, -1, 0.3], [54, 5, 1.25], [57, 10, 0.3]]),
    pen([[13, 16, 0.3], [52, 10.5, 0.8], [97, 10, 0.2]]),
    // 广's sweep in red, stretched into a long hairline swash.
    R(pen([[17, 12, 1.7], [18, 44, 1.15], [13, 72, 0.8], [2, 98, 0.4], [-12, 112, 0.2], [-20, 113, 0.02]])),
    // 林, packed small: each 木's sweep runs back up into its dot/foot.
    pen([[25, 28, 0.25], [49, 26.5, 0.55]]),
    pen([[38, 17, 1], [38.5, 46, 0.12]]),
    pen([[37, 31, 0.85], [31, 40, 0.55], [25, 45, 0.12], [34, 40, 0.08], [43, 34, 0.3], [47, 40, 1.05], [49, 43, 0.2]]),
    pen([[55, 28, 0.25], [89, 26.5, 0.55]]),
    pen([[72, 17, 1], [72.5, 46, 0.12]]),
    pen([[71, 31, 0.85], [64, 40, 0.55], [56, 47, 0.1], [66, 40, 0.06], [74, 32, 0.3], [83, 39, 1.1], [93, 45, 0.06]]),
    // 鬼: head flick, the boxed 田 with its inner bars zig-zagged, then the legs.
    pen([[54, 47, 1.1], [51, 52, 0.6], [46, 56, 0.08]]),
    pen([[33, 55, 1.5], [34.5, 68, 0.95], [34, 80, 0.05]]),
    pen([[34, 57, 0.3], [58, 55, 0.6], [81, 54.5, 1], [81, 54.5, 1], [80, 67, 1], [79, 79, 0.4]]),
    pen([[57, 56, 0.8], [57.5, 78, 0.5]]),
    pen([[36, 67, 0.3], [79, 65.5, 0.55], [56, 71.5, 0.08], [36, 77, 0.3], [79, 76, 0.55]]),
    pen([[48, 78, 1.1], [43, 88, 0.75], [27, 99, 0.04]]),
    R(pen([[62, 78, 1.1], [62.5, 90, 1], [67, 96, 0.8], [84, 96.5, 0.7], [101, 95, 0.55], [101, 95, 0.55], [105, 83, 0.04]])),
    // 厶 as a heavy ink wedge with its dot.
    pen([[81, 78, 1.5], [76, 84, 1.3], [72, 88, 1], [72, 88, 1], [86, 86, 0.6], [90, 82, 0.1], [86, 80, 0.3], [89, 85, 1.3], [92, 90, 0.3]]),
  ],
  法: [
    // 氵 in one cursive line: dot, hairline, dot, hairline down, sharp rising flick.
    pen([[10, 8, 0.3], [15, 14, 1.3], [19, 21, 0.45], [12, 29, 0.08], [7, 35, 0.3], [12, 41, 1.25], [16, 47, 0.4], [10, 64, 0.08], [5, 89, 0.6], [5, 89, 0.6], [14, 74, 1.15], [23, 59, 0.4], [28, 51, 0.02]]),
    // 去: short bar, upright, long bar.
    pen([[38, 30, 0.3], [64, 28, 0.6], [89, 27, 0.25]]),
    pen([[62, 6, 1.65], [63.5, 32, 1], [63.5, 53, 0.1]]),
    pen([[26, 56, 0.3], [62, 50.5, 0.8], [99, 50, 0.2]]),
    // 厶: the falling stroke turns sharply and runs right, then the red dot.
    pen([[61, 55, 1.15], [52, 72, 0.95], [42, 88, 0.75], [42, 88, 0.75], [64, 85, 0.55], [88, 81, 0.08]]),
    R(pen([[76, 67, 0.3], [84, 77, 1.5], [94, 92, 0.2]])),
  ],
};

/* ---------- lockup ---------- */

const W = 520;
const HGT = 252;
const LAYOUT = [
  { ch: '诺', x: 150, y: 36, size: 64, rot: -4 },
  { ch: '亚', x: 224, y: 40, size: 60, rot: 3 },
  { ch: '的', x: 294, y: 34, size: 66, rot: -3 },
  { ch: '魔', x: 138, y: 102, size: 114, rot: -6 },
  { ch: '法', x: 268, y: 106, size: 108, rot: 4 },
];
const HALO = 6.5; // white halo width in lockup units
const RIM = 4; // extra pastel rim outside the white halo

// All outlines share one winding direction so overlapping strokes merge under the nonzero fill rule
// instead of punching holes in each other.
const signedArea = (pts) => pts.reduce((sum, [x, y], i) => {
  const [nx, ny] = pts[(i + 1) % pts.length];
  return sum + (x * ny - nx * y);
}, 0);
const pathOf = (shapes) => shapes
  .map((pts) => (signedArea(pts) < 0 ? [...pts].reverse() : pts))
  .map((pts) => `M${pts.map(([x, y]) => `${fmt(x)} ${fmt(y)}`).join('L')}Z`)
  .join('');

const defs = [
  '<linearGradient id="ink" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1a0e2c"/><stop offset=".6" stop-color="#2a1448"/><stop offset="1" stop-color="#43207a"/></linearGradient>',
  `<linearGradient id="accent" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${PINK}"/><stop offset=".55" stop-color="#e04fc8"/><stop offset="1" stop-color="${PURPLE}"/></linearGradient>`,
];
const rim = [];
const halo = [];
const ink = [];
LAYOUT.forEach(({ ch, x, y, size, rot }, i) => {
  const black = [];
  const red = [];
  GLYPHS[ch].forEach((item) => (item.red ? red.push(...item.shapes) : black.push(...item)));
  const k = size / 100;
  const transform = `translate(${x} ${y}) rotate(${rot} ${size / 2} ${size / 2}) scale(${fmt(k * 1000) / 1000})`;
  defs.push(`<path id="g${i}k" d="${pathOf(black)}"/>`);
  if (red.length) defs.push(`<path id="g${i}r" d="${pathOf(red)}"/>`);
  const uses = `<use href="#g${i}k"/>${red.length ? `<use href="#g${i}r"/>` : ''}`;
  rim.push(`<g transform="${transform}" stroke-width="${fmt((HALO + RIM) / k)}">${uses}</g>`);
  halo.push(`<g transform="${transform}" stroke-width="${fmt(HALO / k)}">${uses}</g>`);
  ink.push(`<g transform="${transform}"><use href="#g${i}k" fill="${INK}"/>${red.length ? `<use href="#g${i}r" fill="${ACCENT}"/>` : ''}</g>`);
});

// Ink splatter in pink and purple, plus four-point sparkles scattered around the lockup.
const star = (cx, cy, r) => {
  const pts = [];
  for (let i = 0; i < 8; i += 1) {
    const a = (i / 8) * Math.PI * 2 - Math.PI / 2;
    const d = i % 2 === 0 ? r : r * 0.28;
    pts.push([cx + Math.cos(a) * d, cy + Math.sin(a) * d]);
  }
  return pts;
};
const pinkBits = [
  ellipse(130, 214, 3.4, 2.8, 0.4), ellipse(139, 227, 1.3, 1.3), ellipse(401, 188, 1.4, 1.4),
  star(372, 44, 9), star(118, 92, 6), star(254, 99, 4.5),
];
const purpleBits = [
  ellipse(122, 222, 1.9, 1.6), ellipse(392, 196, 2.6, 2.1, -0.3), ellipse(352, 60, 1.6, 1.3),
  star(386, 58, 5), star(404, 120, 7.5), star(206, 236, 4),
];
defs.push(`<path id="pinkBits" d="${pathOf(pinkBits)}"/><path id="purpleBits" d="${pathOf(purpleBits)}"/>`);
rim.push(`<g stroke-width="${4 + RIM}"><use href="#pinkBits"/><use href="#purpleBits"/></g>`);
halo.push('<g stroke-width="4"><use href="#pinkBits"/><use href="#purpleBits"/></g>');
ink.push(`<use href="#pinkBits" fill="${PINK}"/><use href="#purpleBits" fill="${PURPLE}"/>`);

// Brace rules and diamond ornaments (stroked line art).
const rule = 'M8 16H170C182 16 186 16 192 8Q200 0 208 8C214 16 218 16 230 16H392M8 16q-5 -6 2 -10M392 16q5 -6 -2 -10';
const ruleThin = 'M34 21H180M220 21H366';
const orn = 'M2 14H12M28 14H38M20 6L28 14L20 22L12 14ZM20 22V27';
const ornFill = 'M20 10L24 14L20 18L16 14ZM20 27l1.6 4 4 1.6-4 1.6-1.6 4-1.6-4-4-1.6 4-1.6z';
[['translate(64 6) scale(0.98 1)'], ['translate(64 246) scale(0.98 -1)']].forEach(([t]) => {
  for (const [layer, extra] of [[rim, HALO + RIM], [halo, HALO]]) {
    layer.push(`<g transform="${t}" fill="none" stroke-linecap="round"><path d="${rule}" stroke-width="${2.4 + extra}"/><path d="${ruleThin}" stroke-width="${1.4 + extra}"/></g>`);
  }
  ink.push(`<g transform="${t}" fill="none" stroke-linecap="round"><path d="${rule}" stroke="#2a1448" stroke-width="2.4"/><path d="${ruleThin}" stroke="${PINK}" stroke-width="1.4"/></g>`);
});
[['translate(78 136) scale(1.25)'], ['translate(442 136) scale(-1.25 1.25)']].forEach(([t]) => {
  for (const [layer, extra] of [[rim, HALO + RIM], [halo, HALO]]) {
    layer.push(`<g transform="${t}" stroke-linejoin="round"><path d="${orn}" fill="none" stroke-width="${2 + extra / 1.25}"/><path d="${ornFill}" stroke-width="${extra / 1.25}"/></g>`);
  }
  ink.push(`<g transform="${t}" stroke-linejoin="round"><path d="${orn}" fill="none" stroke="#2a1448" stroke-width="2"/><path d="${ornFill}" fill="${PURPLE}"/><path d="${ornFill.split('Z')[1]}" fill="${PINK}"/></g>`);
});

const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${HGT}" role="img" aria-label="诺亚的魔法">
<!-- Generated by scripts/lettering/magic-title.mjs — hand-drawn lettering, edit the script rather than this file. -->
<defs>${defs.join('')}</defs>
<g fill="${OUTLINE}" stroke="${OUTLINE}" stroke-linejoin="round">${rim.join('')}</g>
<g fill="#fff" stroke="#fff" stroke-linejoin="round">${halo.join('')}</g>
${ink.join('')}
</svg>
`;

writeFileSync(OUT, svg);
console.log(`wrote ${OUT} (${(svg.length / 1024).toFixed(1)} KB)`);
