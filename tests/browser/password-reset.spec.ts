import { expect, test } from '@playwright/test';

for (const register of [true, false]) {
  test(`${register ? 'registration' : 'password reset'} survives a tab reload while checking mail`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 660 });
    await page.route('**/api/submission-control', route => route.fulfill({ json: { registrationEnabled: true } }));
    const path = register ? 'register' : 'password-reset';
    const challengeId = 'pending-verification-challenge';
    await page.route(`**/api/auth/${path}/code`, route => route.fulfill({
      json: { challengeId, expiresIn: 120, retryAfter: 30 },
    }));
    await page.goto(register ? '/#/register' : '/#/login');
    const form = page.locator('.auth-card');
    if (!register) await form.getByRole('button', { name: '忘记密码' }).click();
    const email = form.getByLabel('邮箱', { exact: true });
    const code = form.getByLabel('邮箱验证码');
    const password = form.locator('#auth-password');
    await email.fill('mail@example.com');
    await form.getByRole('button', { name: '获取验证码' }).click();
    await expect(code).toBeFocused();
    await expect(form.getByRole('status')).toContainText('2 分钟');
    await code.fill('456789');
    await password.fill('private-only');
    await page.reload();
    await expect(email).toHaveValue('mail@example.com');
    await expect(form.locator('.verification-code-button')).toBeDisabled();
    await expect(code).toHaveValue('');
    await expect(password).toHaveValue('');
    const storage = await page.evaluate(() => JSON.stringify([sessionStorage, localStorage]));
    expect(storage).not.toContain('456789');
    expect(storage).not.toContain('private-only');
    if (register) await form.getByLabel('姓名 / 昵称').fill('新用户');
    await code.evaluate(input => {
      const data = new DataTransfer();
      data.setData('text/plain', '012 345');
      input.dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: data }));
    });
    await expect(code).toHaveValue('012345');
    await password.fill('private-only');
    await form.getByLabel('确认密码').fill('private-only');
    let body;
    await page.route(`**/api/auth/${path}`, route => {
      body = route.request().postDataJSON();
      return route.fulfill({ status: 400, json: { detail: '验证码无效或已过期' } });
    });
    await form.locator('button[type=submit]').click();
    await expect(form.getByRole('alert')).toContainText('验证码无效');
    expect(body).toMatchObject({ email: 'mail@example.com', challengeId, verificationCode: '012345' });
    await email.fill('someone@example.com');
    await expect(code).toHaveValue('');
    await expect(form.locator('.verification-code-button')).toBeEnabled();
    expect(await page.evaluate(() => JSON.stringify(sessionStorage))).not.toContain(challengeId);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  });
}

test('focused credentials stay legible in both themes, including revealed passwords', async ({ page }) => {
  await page.route('**/api/submission-control', route => route.fulfill({ json: { registrationEnabled: true } }));
  await page.goto('/#/login');
  const form = page.locator('.auth-card');
  const password = form.getByLabel('密码', { exact: true });
  for (const theme of ['light', 'dark']) {
    await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
    for (const field of [form.locator('input[type=email]'), password]) {
      await field.fill('demo@example.com');
      const colors = await field.evaluate(input => ({
        surface: getComputedStyle(input.parentElement!).backgroundColor,
        ink: getComputedStyle(input).color,
      }));
      expect(colors.surface).toBe(theme === 'light' ? 'rgb(54, 68, 91)' : 'rgb(32, 46, 68)');
      expect(colors.ink).toBe('rgb(248, 250, 252)');
    }
    await form.getByRole('button', { name: '显示密码' }).click();
    await expect(password).toHaveAttribute('type', 'text');
    await expect(password).toHaveCSS('color', 'rgb(248, 250, 252)');
    await form.getByRole('button', { name: '隐藏密码' }).click();
  }
});

test('password recovery works with registration closed and binds the code to the email', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await page.route('**/api/submission-control', route => route.fulfill({ json: { registrationEnabled: false } }));
  await page.route('**/api/auth/password-reset/code', route => route.fulfill({
    json: { challengeId: 'challenge-for-web-test', retryAfter: 60, message: '请查收重置验证码' },
  }));
  const requests: unknown[] = [];
  await page.route('**/api/auth/password-reset', route => {
    requests.push(route.request().postDataJSON());
    return route.fulfill({ status: 204 });
  });
  await page.goto('/#/login');
  const form = page.locator('.auth-card');
  await expect(form.locator('.auth-switch')).toBeDisabled();
  const email = form.locator('input[type=email]');
  await email.fill('first@example.com');
  await form.locator('#auth-password').fill('unused123');
  await form.getByRole('button', { name: '忘记密码' }).click();
  const password = form.getByLabel('新密码', { exact: true });
  await expect(password).toHaveValue('');
  const code = form.getByLabel('邮箱验证码');
  const send = form.locator('.verification-code-button');
  await send.click();
  await expect(form.getByRole('status')).toContainText('请查收');
  await code.fill('123456');
  await email.fill('user@example.com');
  await expect(code).toHaveValue('');
  await expect(send).toBeEnabled();
  await send.click();
  await expect(form.getByRole('status')).toContainText('请查收');
  await code.fill('012345');
  await password.fill('new-secret');
  await form.getByLabel('确认密码').fill('mismatch');
  await form.getByRole('button', { name: '重置密码' }).click();
  await expect(form.getByRole('alert')).toContainText('不一致');
  expect(requests).toHaveLength(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await form.getByLabel('确认密码').fill('new-secret');
  await form.getByRole('button', { name: '重置密码' }).click();
  await expect(form.getByRole('status')).toContainText('密码已重置');
  await expect(email).toHaveValue('user@example.com');
  await expect(form.getByLabel('密码', { exact: true })).toHaveValue('');
  expect(requests).toEqual([{
    email: 'user@example.com', challengeId: 'challenge-for-web-test', verificationCode: '012345', newPassword: 'new-secret',
  }]);
});
