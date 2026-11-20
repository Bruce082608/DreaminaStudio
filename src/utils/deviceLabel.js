// A short, human label for a sign-in's browser User-Agent ("Windows · Edge").
const SYSTEMS = [
  [/iPhone|iPad|iPod/, 'iOS'],
  [/HarmonyOS/, 'HarmonyOS'],
  [/Android/, 'Android'],
  [/Windows/, 'Windows'],
  [/Mac OS X|Macintosh/, 'macOS'],
  [/CrOS/, 'ChromeOS'],
  [/Linux/, 'Linux'],
];

// Order matters: Edge, Opera and in-app browsers also claim Chrome and Safari.
const BROWSERS = [
  [/MicroMessenger/, '微信'],
  [/DingTalk/, '钉钉'],
  [/Edg(?:e|A|iOS)?\//, 'Edge'],
  [/OPR\/|Opera/, 'Opera'],
  [/QQBrowser/, 'QQ 浏览器'],
  [/UCBrowser/, 'UC 浏览器'],
  [/Firefox\/|FxiOS/, 'Firefox'],
  [/Chrome\/|CriOS/, 'Chrome'],
  [/Safari\//, 'Safari'],
];

function firstMatch(rules, value) {
  const rule = rules.find(([pattern]) => pattern.test(value));
  return rule ? rule[1] : '';
}

export function deviceLabel(userAgent) {
  const value = String(userAgent || '');
  const parts = [firstMatch(SYSTEMS, value), firstMatch(BROWSERS, value)].filter(Boolean);
  return parts.length ? parts.join(' · ') : '未知设备';
}
