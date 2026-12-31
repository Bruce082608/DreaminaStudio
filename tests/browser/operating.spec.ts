import { expect, test } from '@playwright/test';

test('admin reports visualize expenses and manage one-off and monthly entries', async ({ page }) => {
  const admin = { id: 'test-admin', name: '管理员', email: 'admin@example.test', role: 'admin', status: 'active' };
  const auth = { token: 'test-token', user: admin };
  const today = '2026-11-28';
  const entryDate = '2026-11-27';
  const endpoint = '/admin/operating-analysis';
  let expense: { id: string; title: string; category: string; amountFen: number; expenseDate: string; version: number; recurringMonthly?: boolean } | null = null;
  let monthly: { id: string; title: string; category: string; amountFen: number; expenseDate: string; nextExpenseDate: string } | null = null;
  const totals = (incomeFen: number, expenseFen: number) => ({ incomeFen, expenseFen, netFen: incomeFen - expenseFen });

  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
  }, auth);
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.slice(4);
    if (path === '/auth/refresh') return route.fulfill({ json: auth });
    if (path === '/notifications/stream') return route.fulfill({ contentType: 'text/event-stream', body: ': heartbeat\n\n' });
    if (['/admin/users', '/admin/agent/runs', '/admin/credit-transactions', '/notifications'].includes(path)) {
      return route.fulfill({ json: [] });
    }
    if (path === endpoint) {
      const date = url.searchParams.get('date') || today;
      const daily = Array.from({ length: 30 }, (_, index) => {
        const day = `2026-11-${String(index + 1).padStart(2, '0')}`;
        return { date: day, ...totals(day === today ? 5000 : day === entryDate ? 1000 : 0, day === expense?.expenseDate ? expense.amountFen : 0) };
      });
      return route.fulfill({ json: { date, today, daily, day: daily.find((day) => day.date === date),
        month: totals(6000, expense?.amountFen ?? 0), expenses: expense ? [expense] : [], monthlyExpenses: monthly ? [monthly] : [] } });
    }
    if (path === `${endpoint}/expenses` && request.method() === 'POST') {
      const body = request.postDataJSON();
      expect(body).toMatchObject({ expenseDate: entryDate, category: 'hosting', title: '服务器续费', amountCny: '20.25' });
      expect(body.id).toMatch(/^[A-Za-z0-9_-]{12,}$/);
      expense = { id: body.id, category: body.category, title: body.title, amountFen: 2025, expenseDate: entryDate, version: 1 };
      return route.fulfill({ status: 201, json: expense });
    }
    if (path === `${endpoint}/expenses/${expense?.id}` && request.method() === 'PUT' && expense) {
      expect(request.postDataJSON()).toMatchObject({ amountCny: '5.50', version: 1 });
      expense = { ...expense, amountFen: 550, version: 2 };
      return route.fulfill({ json: expense });
    }
    if (path === `${endpoint}/expenses/${expense?.id}` && request.method() === 'DELETE') {
      expect(url.searchParams.get('version')).toBe('2');
      expense = null;
      return route.fulfill({ status: 204 });
    }
    if (path === `${endpoint}/monthly-expenses` && request.method() === 'POST') {
      const body = request.postDataJSON();
      expect(body).toMatchObject({ expenseDate: entryDate, category: 'storage', title: '对象存储月费', amountCny: '8.25' });
      monthly = { id: body.id, category: body.category, title: body.title, expenseDate: entryDate, amountFen: 825, nextExpenseDate: '2026-12-27' };
      expense = { id: `${body.id}:2026-11`, category: body.category, title: body.title,
        expenseDate: entryDate, amountFen: 825, version: 1, recurringMonthly: true };
      return route.fulfill({ status: 201, json: monthly });
    }
    if (path === `${endpoint}/monthly-expenses/${monthly?.id}` && request.method() === 'DELETE') {
      monthly = null;
      return route.fulfill({ status: 204 });
    }
    return route.fulfill({ json: {} });
  });

  await page.goto('/#/admin');
  await page.getByRole('button', { name: '营业分析', exact: true }).click();
  const day = page.getByRole('region', { name: '当日', exact: true });
  const month = page.getByRole('region', { name: '当月', exact: true });
  await expect(day.getByText('¥50.00', { exact: true })).toHaveCount(2);
  await expect(month.getByText('¥60.00', { exact: true })).toHaveCount(2);
  const axis = page.getByRole('group', { name: '纵轴金额（元）' });
  await expect(axis.getByText('0', { exact: true })).toBeVisible();
  await expect(axis.getByText('60', { exact: true })).toBeVisible();

  await page.getByRole('button', { name: /^2026-11-27，收入/ }).click();
  const form = page.getByRole('form', { name: '登记支出' });
  await expect(form.getByLabel('发生日期')).toHaveValue(entryDate);
  await form.getByLabel('支出名称').fill('服务器续费');
  await form.getByLabel('支出类别').selectOption('hosting');
  await form.getByLabel('金额（元）').fill('20.25');
  await form.getByRole('button', { name: '登记支出' }).click();
  const ledger = page.getByRole('table', { name: '2026-11 支出明细' });
  await expect(ledger.getByText('¥20.25')).toBeVisible();
  await expect(day.getByText('-¥10.25')).toBeVisible();
  await expect(month.getByText('¥39.75')).toBeVisible();
  const breakdown = page.getByRole('region', { name: '当月支出构成' });
  await expect(breakdown.getByRole('listitem').filter({ hasText: '服务器' })).toContainText('100%');
  await page.getByRole('button', { name: '差额折线图' }).click();
  await expect(axis.getByText('-20', { exact: true })).toBeVisible();
  await expect(page.locator('canvas.admin-operating-net-line')).toBeVisible();

  await ledger.getByRole('button', { name: '编辑 服务器续费' }).click();
  await page.getByRole('form', { name: '编辑支出' }).getByLabel('金额（元）').fill('5.50');
  await page.getByRole('button', { name: '保存修改' }).click();
  await expect(ledger.getByText('¥5.50')).toBeVisible();
  await expect(day.getByText('¥4.50')).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(month).toBeVisible();
  page.once('dialog', (dialog) => dialog.accept());
  await ledger.getByRole('button', { name: '作废 服务器续费' }).click();
  await expect(page.getByText('该月暂无登记支出。')).toBeVisible();
  await expect(day.getByText('¥10.00', { exact: true })).toHaveCount(2);

  await form.getByRole('checkbox', { name: '每月固定支出' }).check();
  await expect(form.getByLabel('首次发生日期')).toHaveValue(entryDate);
  await form.getByLabel('支出名称').fill('对象存储月费');
  await form.getByLabel('支出类别').selectOption('storage');
  await form.getByLabel('金额（元）').fill('8.25');
  await form.getByRole('button', { name: '登记支出' }).click();
  const monthlyList = page.getByRole('table', { name: '每月固定支出' });
  await expect(monthlyList.getByText('2026-12-27')).toBeVisible();
  await expect(day.getByText('¥1.75')).toBeVisible();
  page.once('dialog', (dialog) => dialog.dismiss());
  await monthlyList.getByRole('button', { name: '停止记账 对象存储月费' }).click();
  await expect(monthlyList).toBeVisible();
  page.once('dialog', (dialog) => dialog.accept());
  await monthlyList.getByRole('button', { name: '停止记账 对象存储月费' }).click();
  await expect(monthlyList).toHaveCount(0);
  await expect(ledger.getByText('固定支出', { exact: true })).toBeVisible();
  await expect(day.getByText('¥1.75')).toBeVisible();
});
