const STORAGE_KEY = 'dreamina_desktop_text_size';
const DEFAULT_TEXT_SIZE = '100';

export const DESKTOP_TEXT_SIZE_OPTIONS = [
  { value: '90', label: '90% · 较小' },
  { value: '100', label: '100% · 标准' },
  { value: '110', label: '110% · 较大' },
  { value: '120', label: '120% · 最大' },
];

function normalizeTextSize(value) {
  return DESKTOP_TEXT_SIZE_OPTIONS.some((option) => option.value === value) ? value : DEFAULT_TEXT_SIZE;
}

export function getDesktopTextSize() {
  const current = document.documentElement.dataset.desktopTextSize;
  if (current) return normalizeTextSize(current);
  try {
    return normalizeTextSize(window.localStorage.getItem(STORAGE_KEY));
  } catch {
    return DEFAULT_TEXT_SIZE;
  }
}

export function setDesktopTextSize(value) {
  const size = normalizeTextSize(value);
  document.documentElement.dataset.desktopTextSize = size;
  try {
    window.localStorage.setItem(STORAGE_KEY, size);
  } catch {
    // The selected text size still applies to the current window.
  }
}
