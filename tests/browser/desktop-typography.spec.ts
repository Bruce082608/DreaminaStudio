import { expect, test, type Page } from '@playwright/test';
import { mockDesktop } from './desktop-fixture';

// Type and spacing of the desktop client, in CSS pixels. The numbers were measured on pictures of the
// reference app at 125% display scale in a window of about 1345 x 914.
test.use({ viewport: { width: 1345, height: 914 }, deviceScaleFactor: 1.25 });

/** Boxes, first-character positions and computed type of the main elements, relative to what surrounds them. */
async function measure(page: Page) {
  await page.goto('/?desktop=1#/create');
  await expect(page.locator('.dt-welcome')).toBeVisible();
  await expect(page.getByRole('navigation', { name: '工作台导航' }).getByText('雪山脚下的木屋')).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  return page.evaluate(() => {
    const one = (selector: string, root: ParentNode = document) => root.querySelector(selector) as HTMLElement;
    const rect = (node: Element) => node.getBoundingClientRect();
    const middle = (node: Element) => { const r = rect(node); return r.top + r.height / 2; };
    const letters = (node: Element) => {
      const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
      let text = walker.nextNode() as Text | null;
      while (text && !text.data.trim()) text = walker.nextNode() as Text | null;
      const range = document.createRange();
      range.selectNodeContents(text!);
      return range.getBoundingClientRect();
    };
    const type = (node: Element) => { const s = getComputedStyle(node); return `${s.fontSize} ${s.fontWeight} ${s.letterSpacing}`; };
    const round = (value: number) => Math.round(value * 10) / 10;

    const rail = one('.dt-rail');
    const nav = [...rail.querySelectorAll('.dt-rail-nav .dt-rail-item, .dt-rail-head .dt-rail-item')] as HTMLElement[];
    const [add, ...links] = nav.sort((a, b) => rect(a).top - rect(b).top);
    const label = one('.dt-rail-recent .dt-rail-section-toggle') || one('.dt-rail-recent h2');
    const rows = [...rail.querySelectorAll('.dt-rail-recent .dt-rail-project')] as HTMLElement[];
    const above = one('.dt-rail-folders li:last-child .dt-rail-item') || links[links.length - 1];
    const composer = one('.single-composer');
    const prompt = one('.single-composer textarea') as HTMLTextAreaElement;
    const promptStyle = getComputedStyle(prompt);
    const greeting = one('.dt-welcome h1');
    const foot = one('.dt-composer-foot');
    const firstControl = one('.single-dropdown-trigger, .folder-picker-trigger', foot);
    const footText = one('strong', firstControl);
    const crumb = one('.dt-titlebar-crumb');
    const box = rect(composer);
    return {
      '侧栏宽': round(rect(rail).width),
      '模式切换宽': round(rect(one('.dt-mode-switch')).width),
      '模式切换高': round(rect(one('.dt-mode-switch')).height),
      '标题字': type(crumb),
      '标题距侧栏': round(letters(crumb).left - rect(rail).right),
      '侧栏行字': type(one('span', links[0])),
      '侧栏行高': round(rect(add).height),
      '侧栏行距': round(rect(links[1]).top - rect(links[0]).top),
      '侧栏行圆角': getComputedStyle(add).borderTopLeftRadius,
      '侧栏图标中心': round(rect(one('svg', links[0])).left + rect(one('svg', links[0])).width / 2 - rect(links[0]).left),
      '侧栏文字起点': round(letters(one('span', links[0])).left - rect(links[0]).left),
      '分组标题字': type(label),
      '分组标题起点': round(letters(label).left - rect(rail).left),
      '分组标题到首行': round(middle(rows[0]) - middle(label)),
      '上一行到分组标题': round(middle(label) - middle(above)),
      '任务行字': type(one('strong', rows[0])),
      '任务行起点': round(letters(one('strong', rows[0])).left - rect(rail).left),
      '底栏高': round(rect(one('.dt-rail-foot')).height),
      '问候语字': type(greeting),
      '问候语行高': getComputedStyle(greeting).lineHeight,
      '问候语到输入框': round(box.top - rect(greeting).bottom),
      '输入框宽': round(box.width),
      '输入框高': round(box.height),
      '输入框圆角': getComputedStyle(composer).borderTopLeftRadius,
      '输入框顶部占窗口高': `${Math.round((box.top / window.innerHeight) * 100)}%`,
      '输入文字': type(prompt),
      '输入行高': promptStyle.lineHeight,
      '输入文字左距': round(rect(prompt).left + parseFloat(promptStyle.paddingLeft) - box.left),
      '输入文字上距': round(rect(prompt).top + parseFloat(promptStyle.paddingTop) - box.top),
      '框内按钮中心距边': round(box.right - rect(one('.single-submit-icon')).left - rect(one('.single-submit-icon')).width / 2),
      '框内按钮中心距底': round(box.bottom - middle(one('.single-submit-icon'))),
      '框下控件字': type(footText),
      '框下控件中心': round(middle(firstControl) - box.bottom),
      '框下图标左距': round(rect(one('svg', firstControl)).left - box.left),
      '框下图标到文字': round(letters(footText).left - rect(one('svg', firstControl)).right),
    };
  });
}

const target = {
  '侧栏宽': 316,
  '模式切换宽': 70,
  '模式切换高': 28,
  '标题字': '14px 400 normal',
  '标题距侧栏': 16,
  '侧栏行字': '14px 400 normal',
  '侧栏行高': 32,
  '侧栏行距': 34,
  '侧栏行圆角': '8px',
  '侧栏图标中心': 18,
  '侧栏文字起点': 36,
  '分组标题字': '12px 400 normal',
  '分组标题起点': 18,
  '分组标题到首行': 34,
  '上一行到分组标题': 52,
  '任务行字': '14px 400 normal',
  '任务行起点': 18,
  '底栏高': 46,
  '问候语字': '32px 900 normal',
  '问候语行高': '40px',
  '问候语到输入框': 24,
  '输入框宽': 656,
  '输入框高': 103,
  '输入框圆角': '14px',
  '输入框顶部占窗口高': '50%',
  '输入文字': '15px 400 normal',
  '输入行高': '22.5px',
  '输入文字左距': 16,
  '输入文字上距': 12,
  '框内按钮中心距边': 23,
  '框内按钮中心距底': 23,
  '框下控件字': '14px 400 normal',
  '框下控件中心': 22,
  '框下图标左距': 13,
  '框下图标到文字': 6,
};

test('Windows studio keeps the measured type and spacing', async ({ page }) => {
  await mockDesktop(page, 'light');
  const now = await measure(page);
  if (process.env.DESKTOP_SCREENSHOTS) {
    for (const [key, value] of Object.entries(target)) console.log(`MEASURE | ${key} | ${value} | ${now[key as keyof typeof now]}`);
  }
  for (const [key, value] of Object.entries(target)) {
    const actual = now[key as keyof typeof now];
    // Half a pixel either way is what one device pixel can move at 125%.
    if (typeof value === 'number') expect.soft(Math.abs((actual as number) - value), `${key}: ${actual}, expected ${value}`).toBeLessThanOrEqual(0.6);
    else expect.soft(actual, key).toBe(value);
  }
});
