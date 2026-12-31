import { expect, test, type Page } from '@playwright/test';
import { mockDesktop } from './desktop-fixture';

// Pictures of the desktop client for reviewing its look, not regressions. They only run when
// DESKTOP_SCREENSHOTS names a folder (see .github/workflows/desktop-screenshots.yml), all data is made up.
const output = process.env.DESKTOP_SCREENSHOTS || '';
test.skip(!output, 'Set DESKTOP_SCREENSHOTS to a folder to take the pictures.');

for (const theme of ['light', 'dark']) {
  test.describe(theme, () => {
    const shot = async (page: Page, name: string) => {
      await page.waitForTimeout(700);
      await page.screenshot({ path: `${output}/${theme}-${name}.png` });
    };
    const nav = (page: Page) => page.getByRole('navigation', { name: '工作台导航' });
    test.use({ viewport: { width: 1345, height: 914 }, deviceScaleFactor: 1.25 });

    test('sign-in', async ({ page }) => {
      await mockDesktop(page, theme, { signedOut: true });
      await page.goto('/?desktop=1#/login');
      await expect(page.locator('.dt-auth-submit')).toBeVisible();
      await shot(page, '01-login');
    });

    test('creation', async ({ page }) => {
      await mockDesktop(page, theme);
      await page.goto('/?desktop=1#/create');
      await expect(page.locator('.dt-welcome')).toBeVisible();
      await expect(nav(page).getByText('雪山脚下的木屋')).toBeVisible();
      await shot(page, '02-create');
      const taskType = page.getByRole('button', { name: /^任务类型：/ });
      if (await taskType.count()) {
        await taskType.click();
        await shot(page, '02b-task-types');
        await page.getByRole('tab', { name: '全能参考' }).click();
        await shot(page, '02c-references');
      }
      await page.locator('.dt-composer-foot .single-dropdown-control.is-model .single-dropdown-trigger').click();
      await shot(page, '03-model-menu');
      await page.keyboard.press('Escape');
      await nav(page).getByRole('button', { name: '设置', exact: true }).click();
      await shot(page, '04-settings');
      await page.keyboard.press('Escape');
      await nav(page).getByRole('button', { name: /雨后街道的电影海报/ }).click();
      await expect(page.locator('.single-result-panel')).toBeVisible();
      await shot(page, '05-task');
      await page.locator('.dt-stage-scroll').evaluate((node) => { node.scrollTop = 0; });
      await shot(page, '05b-earlier-tasks');
      await page.setViewportSize({ width: 920, height: 620 });
      await page.getByRole('button', { name: '收起侧栏' }).click();
      await shot(page, '06-small-window');
    });

    test('director', async ({ page }) => {
      await mockDesktop(page, theme);
      await page.goto('/?desktop=1#/create');
      await page.getByRole('radiogroup', { name: '工作模式' }).getByRole('radio', { name: '导演' }).click();
      await expect(page.getByText('第二个镜头再暗一些。')).toBeVisible();
      await shot(page, '07-director');
      await nav(page).getByRole('button', { name: '新建会话' }).click();
      await shot(page, '08-director-new');
    });

    test('history and assets', async ({ page }) => {
      await mockDesktop(page, theme);
      await page.goto('/?desktop=1#/create');
      await nav(page).getByRole('button', { name: /^任务记录/ }).click();
      await shot(page, '09-history');
      await nav(page).getByRole('button', { name: '打开资产库' }).click();
      await shot(page, '10-assets');
    });

    test('account pages', async ({ page }) => {
      await mockDesktop(page, theme);
      await page.goto('/?desktop=1#/create');
      await nav(page).getByRole('button', { name: '设置', exact: true }).click();
      await page.getByRole('button', { name: '账号与偏好' }).click();
      await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('个人中心');
      await shot(page, '11-profile');
      await page.getByRole('button', { name: '充值' }).first().click();
      await shot(page, '12-credits');
      await page.getByRole('button', { name: '返回个人中心' }).click();
      await page.locator('.dt-titlebar').getByRole('button', { name: '设置' }).click();
      await page.getByRole('button', { name: '管理后台' }).click();
      await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('管理后台');
      await shot(page, '13-admin');
    });
  });
}
