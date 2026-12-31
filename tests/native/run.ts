import { execFileSync, spawn, type ChildProcess } from 'node:child_process';
import { mkdirSync, readdirSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { chromium, type Page } from '@playwright/test';
import { session } from './data';

// Starts the compiled client against the sample backend and photographs its real window.
const out = resolve('screenshots/native');
mkdirSync(out, { recursive: true });
const exe = resolve('desktop/dist', readdirSync('desktop/dist').find((name) => name.endsWith('.exe'))!);
const home = join(process.env.LOCALAPPDATA!, 'DreaminaStudio');
const powershell = (...args: string[]) => process.stdout.write(execFileSync('powershell', ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', 'tests/native/win32.ps1', ...args], { encoding: 'utf8' }));
const wait = (ms: number) => new Promise((done) => { setTimeout(done, ms); });
const failures: string[] = [];

async function connect() {
  let seen = '';
  for (let i = 0; i < 45; i += 1) {
    try {
      const browser = await chromium.connectOverCDP('http://127.0.0.1:9222');
      const page = browser.contexts()[0]?.pages().find((item) => item.url().startsWith('http://127.0.0.1'));
      if (page) return { browser, page };
      seen = `pages: ${browser.contexts().map((context) => context.pages().map((item) => item.url()).join(' ')).join(' | ')}`;
      await browser.close();
    } catch (error) { seen = String(error).split('\n')[0]; }
    await wait(1000);
  }
  console.log(execFileSync('powershell', ['-NoProfile', '-Command', "Get-CimInstance Win32_Process -Filter \"Name='msedgewebview2.exe'\" | ForEach-Object CommandLine; Get-NetTCPConnection -State Listen | Format-Table LocalAddress,LocalPort,OwningProcess"], { encoding: 'utf8' }));
  throw new Error(`the client opened no page, last: ${seen}`);
}

async function tour(theme: string, app: ChildProcess, page: Page) {
  const shot = async (name: string, margin = 0) => {
    await page.mouse.move(700, 12);
    await wait(900);
    powershell('-Mode', 'shot', '-Out', join(out, `${theme}-${name}.png`), '-ProcId', String(app.pid), '-Margin', String(margin));
  };
  const step = async (name: string, run: () => Promise<void>) => {
    try { await run(); } catch (error) { failures.push(`${theme} ${name}: ${String(error).split('\n').slice(0, 4).join(' ')}`); await shot(`failed-${name}`); await page.keyboard.press('Escape'); }
  };
  const nav = page.getByRole('navigation', { name: '工作台导航' });
  const origin = new URL(page.url()).origin;
  page.setDefaultTimeout(10000);

  await page.locator('.dt-auth-submit').waitFor();
  await page.evaluate((mode) => { localStorage.setItem('dreamina_studio_theme', mode); }, theme);
  await page.reload();
  await page.locator('.dt-auth-submit').waitFor();
  await shot('01-login');
  await page.evaluate((value) => {
    const { serverUrl = '', apiPrefix = '' } = (window as unknown as { __DREAMINA_DESKTOP_INFO__: Record<string, string> }).__DREAMINA_DESKTOP_INFO__;
    const endpoint = JSON.stringify([serverUrl, apiPrefix]);
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify({ ...value, desktopEndpoint: endpoint }));
    for (const key of ['dreamina_studio_agent_conversation', `dreamina_studio_agent_conversation:${value.user.id}`]) localStorage.setItem(key, 'chat-1');
  }, session);
  await page.goto(`${origin}/#/create`);
  await page.reload();
  await nav.getByText('雪山脚下的木屋').waitFor();
  console.log(await page.evaluate(() => `page ${window.innerWidth}x${window.innerHeight} at ${window.devicePixelRatio}, ${navigator.userAgent}`));
  await shot('02-create');
  await shot('02-create-on-desktop', 9999);
  await step('typing', async () => {
    await page.locator('.single-composer textarea').fill('清晨的古桥，薄雾贴着水面，镜头缓慢前推，远处亮起一盏灯');
    await shot('03-typing');
  });
  await step('task-types', async () => {
    await page.getByRole('button', { name: /^任务类型：/ }).click();
    await shot('04-task-types');
    await page.keyboard.press('Escape');
  });
  await step('models', async () => {
    await page.locator('.dt-composer-foot .single-dropdown-control.is-model .single-dropdown-trigger').dispatchEvent('click');
    await shot('05-model-menu');
    await page.keyboard.press('Escape');
  });
  await step('result', async () => {
    await nav.getByRole('button', { name: /雨后街道的电影海报/ }).click();
    await page.locator('.single-result-panel').waitFor();
    await shot('06-result');
  });
  await step('director', async () => {
    await page.getByRole('radiogroup', { name: '工作模式' }).getByRole('radio', { name: '导演' }).click();
    await nav.getByRole('button', { name: /晨雾短片分镜/ }).first().dispatchEvent('click');
    await page.getByText('第二个镜头再暗一些。').waitFor();
    await shot('07-director');
    await nav.getByRole('button', { name: '新建会话' }).click();
    await shot('08-director-new');
  });
  await step('history', async () => {
    await nav.getByRole('button', { name: /^任务记录/ }).click();
    await shot('09-history');
  });
  await step('assets', async () => {
    await nav.getByRole('button', { name: '打开资产库' }).click();
    await shot('10-assets');
  });
  await step('settings', async () => {
    await nav.getByRole('button', { name: '设置', exact: true }).click();
    await shot('11-settings');
    await page.getByRole('button', { name: '账号与偏好' }).click();
    await shot('12-profile');
    await page.getByRole('button', { name: '充值' }).first().click();
    await shot('13-credits');
  });
  await step('admin', async () => {
    await page.goto(`${origin}/#/admin`);
    await shot('14-admin');
  });
  await step('sidebar', async () => {
    await page.goto(`${origin}/#/create`);
    await nav.getByText('雪山脚下的木屋').waitFor();
    await page.getByRole('button', { name: /侧边栏|侧栏/ }).first().click();
    await shot('15-sidebar-closed');
    await page.getByRole('button', { name: /侧边栏|侧栏/ }).first().click();
  });
}

for (const theme of ['light', 'dark']) {
  powershell('-Mode', 'desktop', '-Backdrop', String(theme === 'dark' ? 0x2b2724 : 0xd9d4ce));
  mkdirSync(home, { recursive: true });
  writeFileSync(join(home, 'desktop_config.json'), JSON.stringify({ serverUrl: 'http://127.0.0.1:8000', apiPrefix: '', darkTheme: theme === 'dark', autoCheckUpdates: false,
    windowWidth: 1640, windowHeight: 940, windowLeft: 140, windowTop: 50, hasWindowBounds: true, windowMaximized: false, closeToTray: false }));
  const app = spawn(exe, [], { env: { ...process.env, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: '--remote-debugging-port=9222' }, stdio: 'ignore' });
  try {
    const { browser, page } = await connect();
    if (theme === 'dark') await page.evaluate(() => localStorage.removeItem('dreamina_studio_session_auth')).then(() => page.goto(`${new URL(page.url()).origin}/#/login`)).then(() => page.reload());
    await tour(theme, app, page);
    await browser.close();
  } catch (error) {
    failures.push(`${theme}: ${String(error).slice(0, 600)}`);
    powershell('-Mode', 'shot', '-Out', join(out, `${theme}-stopped.png`), '-ProcId', String(app.pid), '-Margin', '60');
  }
  app.kill();
  await wait(4000);
}
if (failures.length) console.log(`PROBLEMS\n${failures.join('\n')}`);
process.exit(failures.length ? 1 : 0);
