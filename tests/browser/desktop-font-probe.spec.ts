import { test } from '@playwright/test';

// Temporary: which installed font matches the reference text. Removed once settled.
test.skip(!process.env.DESKTOP_SCREENSHOTS, 'only for the picture job');
test.use({ viewport: { width: 1345, height: 914 }, deviceScaleFactor: 1.25 });

test('font probe', async ({ page }) => {
  await page.goto('/?desktop=1#/login');
  const fonts = ['Microsoft YaHei UI', 'Microsoft YaHei', 'Segoe UI', 'Segoe UI Variable Text', 'Noto Sans SC', 'Noto Sans', 'DengXian', 'SimHei', 'Inter Variable', 'system-ui'];
  const lines = await page.evaluate((families) => {
    const ctx = document.createElement('canvas').getContext('2d')!;
    const out: string[] = [];
    const strings: [string, number][] = [['encryption', 14], ['Studio', 14], ['GitHub', 14], ['agent', 14], ['Pro', 12], ['新建', 14], ['您的资料库', 14], ['描述任务或提出问题', 15]];
    for (const family of families) {
      const cells = strings.map(([text, size]) => {
        ctx.font = `${size}px "${family}", monospace`;
        if (family === 'system-ui') ctx.font = `${size}px system-ui`;
        const m = ctx.measureText(text);
        return `${text}=${((m.actualBoundingBoxRight + m.actualBoundingBoxLeft) * 1.25).toFixed(1)}/${((m.actualBoundingBoxAscent + m.actualBoundingBoxDescent) * 1.25).toFixed(1)}`;
      });
      out.push(`${family} | ${document.fonts.check(`14px "${family}"`)} | ${cells.join(' ')}`);
    }
    document.body.innerHTML = '';
    document.body.style.cssText = 'margin:0;background:#fff;color:#191919;overflow:auto';
    for (const family of families) {
      const row = document.createElement('div');
      row.style.cssText = `height:32px;line-height:32px;padding-left:16px;white-space:pre;font:14px/32px ${family === 'system-ui' ? family : `"${family}"`}, monospace`;
      row.textContent = '新建   搜索   您的资料库   插件   更多   encryption   Studio   GitHub   agent';
      document.body.append(row);
    }
    const big = document.createElement('div');
    big.style.cssText = 'font:900 32px/60px "Dreamina Serif";padding-left:16px';
    big.textContent = '早上好，接下来做什么';
    document.body.append(big);
    return out;
  }, fonts);
  for (const line of lines) console.log(`FONT | ${line}`);
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${process.env.DESKTOP_SCREENSHOTS}/font-probe.png` });
});
