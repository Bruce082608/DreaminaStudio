import { expect, test, type Locator, type Page, type Route } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readFile, writeFile } from 'node:fs/promises';
import { unzipSync } from 'fflate';

const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==','base64');
// A three-frame blue VP8 clip, small enough to serve directly from a route mock.
const previewClip = Buffer.from([
  'GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAAIxEU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHYTbuM',
  'U6uEElTDZ1OsggElTbuMU6uEHFO7a1OsggIb7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA',
  'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsirXsYMPQkBNgI1MYXZmNjIuMTAuMTAxV0GNTGF2ZjYyLjEwLjEw',
  'MUSJiECCwAAAAAAAFlSua8iuAQAAAAAAAD/XgQFzxYh+ZkskO5fS/ZyBACK1nIN1bmSIgQCGhVZfVlA4g4EBI+ODhAvrwgDgkLCBILqBEpqBAlWw',
  'hFW5gQESVMNn/HNzoGPAgGfImkWjh0VOQ09ERVJEh41MYXZmNjIuMTAuMTAxc3PWY8CLY8WIfmZLJDuX0v1nyKFFo4dFTkNPREVSRIeUTGF2YzYy',
  'LjI0LjEwMCBsaWJ2cHhnyKFFo4hEVVJBVElPTkSHkzAwOjAwOjAwLjYwMDAwMDAwMAAfQ7Z18OeBAKO9gQAAgNACAJ0BKiAAEgAARwiFhYiFhIgC',
  'AgJ1qgP4AgghCD0A/v9NEv/8WFfxYV/FhX/xYV/8/M7txfzmAKOVgQDIALEBAAEQEAAYABhYL/QACHAAo5WBAZAAsQEAARAQABgAGFgv9AAIcAAc',
  'U7trkbuPs4EAt4r3gQHxggGm8IED',
].join(''), 'base64');
const user = { id:'browser-user',name:'Browser User',email:'browser@example.com',role:'user',status:'active',creditBalance:10000 };
const auth = {token:'test-token',user};
const testPricing = {
  videoModels: {
    'seedance2.5': 130, 'seedance2.0': 15, 'seedance2.0fast': 10,
    'seedance2.0_vip': 70, 'seedance2.0fast_vip': 45, 'seedance2.0mini': 30,
  },
  videoResolutionMultipliers: { '480p': 1, '720p': 1, '1080p': 2, '4k': 4 },
  imageModels: {
    '4.6': { '2k': 3, '4k': 6 }, '4.7': { '2k': 3, '4k': 6 }, '5.0': { '2k': 4, '4k': 8 },
    '5.0Pro': { '1.5k': 6, '2k': 8, '4k': 16 }, '5.5': { '1.5k': 4, '2k': 6 },
  },
  imageUpscale: { '2k': 2, '4k': 6, '8k': 12 },
  novelVideoModels: {
    'novel_seedance2.5': { '480p': 80, '720p': 130, '1080p': 420, '4k': 645 },
    'novel_seedance2.5_flash': { '480p': 60, '720p': 125 },
    'novel_seedance2.5_draft': { '480p': 60 },
    'novel_seedance2.5_final': { '1080p': 420 },
    'novel_seedance2.0_vip': { '480p': 40, '720p': 70, '1080p': 165, '4k': 400 },
    'novel_seedance2.0fast_vip': { '480p': 25, '720p': 45 },
    'novel_seedance2.0mini': { '480p': 25, '720p': 30 },
    'novel_wan3.0': { '480p': 45, '720p': 90, '1080p': 215 },
    'novel_happyhorse1.1': { '720p': 90, '1080p': 120 },
  },
  videoUpscale: {
    fast: { '720p': 2, '1080p': 2, '2k': 4, '4k': 8 },
    standard: { '720p': 4, '1080p': 4, '2k': 8 },
    cinema: { '720p': 8, '1080p': 8, '2k': 16, '4k': 32 },
  },
  multiframePer5Seconds: 15,
  arkCreditsPerYuan: 21,
  arkMinimumCredits: 10,
  minimaxCreditsPerYuan: 21,
  minimaxMinimumCredits: 10,
  localVideoPerVideo: 10,
  creditYuanHint: 0.049,
};
const policy = {maxFileBytes:{image:10485760,video:209715200,audio:31457280},maxTotalBytes:524288000,maxReferences:60,maxLibraryAssets:200};
/** The desktop client keeps 视频 / 图片 and the task types in one menu under the composer. */
async function openTaskTypes(page: Page) {
  await page.getByRole('button', { name: /^任务类型：/ }).click();
  const menu = page.getByRole('dialog', { name: '选择任务类型' });
  await expect(menu).toBeVisible();
  return menu;
}

async function app(page: Page, options: {authFailure?: boolean; chat?: boolean; media?: boolean; signedOut?: boolean} = {}) {
  const errors: string[]=[]; const requests: string[]=[]; const uploads: string[]=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.addInitScript(({auth,chat,signedOut})=>{
    if (!localStorage.getItem('test-initialized')) {
      if (!signedOut) localStorage.setItem('dreamina_studio_session_auth',JSON.stringify(auth));
      localStorage.setItem('test-initialized','1');
      localStorage.setItem('dreamina_studio_agent_open',chat?'1':'0');
      localStorage.setItem('dreamina_asset_library_open','0');
      if(chat) localStorage.setItem('dreamina_studio_agent_conversation','conversation-test');
    }
  },{auth,chat:!!options.chat,signedOut:!!options.signedOut});
  await page.route('**/api/**',async route=>{
    const request=route.request(); const url=new URL(request.url()); const path=url.pathname.replace('/api',''); requests.push(path);
    const reply=(body:unknown,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(body)});
    if(path==='/auth/refresh') {
      if(options.authFailure) return reply({detail:'temporary outage'},503);
      return reply(request.headers().authorization === 'Bearer other-token' ? {token:'other-token',user:{...user,id:'other-user'}} : auth);
    }
    if(path==='/health') return reply({status:'alive'});
    if(path==='/billing/me') return reply({balance:10000,pricing:testPricing,transactions:[],packages:[]});
    if(path==='/models/availability') return reply({enabled:{},defaultVideoModel:'seedance2.0fast',updatedAt:1});
    if(path==='/agent/upload-policy') return reply(policy);
    if(path==='/submission-control') return reply({paused:false});
    if(path==='/agent/events'||path==='/notifications/stream') return route.fulfill({contentType:'text/event-stream',body:': heartbeat\n\n'});
    if(path==='/notifications'||path==='/agent/assets') return reply([]);
    if(path==='/agent/folders') return reply({folders:[{key:'folder:unfiled',name:'未归档',runCount:0,system:true}],unfiledKey:'folder:unfiled'});
    // The history lists folders; the cover tile renders the record's media.
    if(path==='/agent/history' && options.media) {const run={id:'media',idea:'过期图片',summaryOnly:true,creationMode:'single',taskType:'text2image',mediaType:'image',status:'completed',stage:'completed',createdAt:1,updatedAt:1,scenes:[{status:'completed',mediaUrls:['/expired.png']}],finalVideoUrl:'/expired.png'};
      return reply({items:[{kind:'folder',id:'folder:unfiled',title:'未归档',system:true,time:1,summaryOnly:true,shotCount:1,counts:{completed:1,active:0,failed:0},downloadCount:0,plans:[],covers:[run],runs:[run]}],nextCursor:null,counts:{all:1,single:1,director:0,failed:0},total:1});}
    if(path==='/agent/history') return reply({items:[],nextCursor:null,counts:{all:0,single:0,director:0,failed:0},total:0});
    if(path==='/agent/runs/media') return reply({id:'media',idea:'过期图片',creationMode:'single',taskType:'text2image',mediaType:'image',status:'completed',stage:'completed',createdAt:1,updatedAt:1,scenes:[{status:'completed',mediaUrls:['/fresh.png']}],finalVideoUrl:'/fresh.png'});
    if(path==='/agent/runs'&&request.method()==='GET') return reply([]);
    if(path==='/agent/uploads'&&request.method()==='POST') {uploads.push(request.headers()['idempotency-key']);return reply({id:'uploaded-'+uploads.length,name:'reference.png',mediaType:'image'});}
    if(path.startsWith('/agent/uploads/')&&request.method()==='HEAD') return route.fulfill({status:200,body:''});
    if(path==='/agent/runs'&&request.method()==='POST') return reply({...request.postDataJSON(),id:'run-created',status:'queued',stage:'queued',progress:0,createdAt:1,updatedAt:1,scenes:[]});
    if(path==='/agent/runs/run-created') return reply({id:'run-created',creationMode:'single',taskType:'image2image',status:'queued',stage:'queued',progress:0,createdAt:1,updatedAt:1,idea:'test',scenes:[]});
    if(path==='/studio-agent/conversations') return reply([{id:'conversation-test',title:'Long chat'}]);
    if(path.endsWith('/activity')) return reply(path === '/studio-agent/conversations/conversation-test/activity'
      ? {exists:true,messageCount:260,uiMessageCount:260,updatedAt:1,directorWorking:false,following:false,contextUsage:{usedTokens:100,maxTokens:10000}}
      : {exists:false,messageCount:0,directorWorking:false,following:false,contextUsage:{usedTokens:0,maxTokens:10000}});
    if(path==='/studio-agent/conversations/conversation-test') {
      const end=Number(url.searchParams.get('before')||260); const start=Math.max(0,end-50);
      return reply({id:'conversation-test',title:'Long chat',updatedAt:1,version:1,before:start||null,totalMessages:260,reasoningEffort:'high',contextUsage:{usedTokens:100,maxTokens:10000},
        messages:Array.from({length:end-start},(_,i)=>({id:'message-'+(start+i),role:(start+i)%2?'assistant':'user',parts:[{type:'text',text:'message '+(start+i)}]}))});
    }
    return reply({});
  });
  return {errors,requests,uploads};
}

test('a missing installer offers web access, a temporary download outage offers retry', async ({ page }) => {
  const { errors } = await app(page, { signedOut: true });
  let offline = true;
  await page.route('**/api/app/desktop/latest?platform=macos', route => route.fulfill({ json: { available: false } }));
  await page.route('**/downloads/desktop-macos-manifest.json', route => route.fulfill({ status: 404, body: '' }));
  await page.route('**/api/app/android/latest', route => {
    if (offline) return route.fulfill({ status: 503, json: { detail: '暂时不可用' } });
    return route.fulfill({ json: { available: true, latest: { versionName: '2.0', downloadUrl: '/app/demo.apk' } } });
  });
  await page.goto('/#/home');
  await page.locator('.cinema-footer').getByRole('button', { name: 'macOS' }).click();
  const dialog = page.getByRole('dialog', { name: /下载客户端/ });
  await expect(dialog).toContainText('macOS 安装包暂未发布');
  await dialog.getByRole('tab', { name: 'Android' }).click();
  await expect(dialog.getByRole('alert')).toContainText('暂时无法获取 Android 版本信息');
  offline = false;
  await dialog.getByRole('button', { name: '重新获取' }).click();
  await expect(dialog.getByRole('button', { name: /下载 Android 版/ })).toBeVisible();
  await expect(dialog).toContainText('v2.0');
  await expect(dialog.getByRole('img', { name: /手机扫码/ })).toHaveCount(0);
  await dialog.getByRole('tab', { name: 'macOS' }).click();
  await dialog.getByRole('button', { name: '使用网页版' }).click();
  await expect(page).toHaveURL(/#\/login$/);
  expect(errors).toEqual([]);
});

test('Windows studio previews a recent task above the composer without replacing the draft', async ({ page }) => {
  const { errors } = await app(page);
  const run = {
    id: 'desktop-recent', idea: '雨后街道的电影海报', creationMode: 'single', taskType: 'text2image',
    mediaType: 'image', status: 'completed', stage: 'completed', createdAt: 1, updatedAt: 1,
    scenes: [{ status: 'completed', mediaUrls: ['/desktop-result.png'] }],
  };
  await page.route('**/api/agent/runs?limit=20', (route) => route.fulfill({ json: [run] }));
  await page.route('**/desktop-result.png', (route) => route.fulfill({ body: png, contentType: 'image/png' }));
  await page.goto('/?desktop=1#/create');

  const navigation = page.getByRole('navigation', { name: '工作台导航' });
  const composer = page.locator('.single-composer');
  const prompt = composer.getByRole('textbox', { name: /提示词/ });
  await expect(page.getByRole('heading', { name: /(凌晨好|上午好|下午好|晚上好)，Browser User/ })).toBeVisible();
  await expect(page.locator('.dt-canvas-tile')).toHaveCount(0);
  await prompt.fill('还在编辑的草稿');

  const recent = navigation.getByRole('button', { name: /雨后街道的电影海报/ });
  await recent.click();
  const result = page.locator('.single-result-panel');
  await expect(result.getByText(run.idea)).toBeVisible();
  await expect(result.getByRole('img', { name: '生成结果 1' })).toBeVisible();
  await expect(recent).toHaveAttribute('aria-current', 'true');
  await expect(prompt).toHaveValue('还在编辑的草稿');
  expect((await result.boundingBox())!.y).toBeLessThan((await composer.boundingBox())!.y);
  expect(errors).toEqual([]);
});

test('Windows studio opens project folders and remembers collapsed navigation', async ({ page }) => {
  const { errors } = await app(page);
  await page.setViewportSize({ width: 920, height: 620 });
  const folders = [
    { key: 'folder:unfiled', name: '未归档', runCount: 0, system: true },
    { key: 'folder:frames', name: '镜头项目', runCount: 0 },
  ];
  await page.route('**/api/agent/folders', (route) => route.fulfill({ json: { folders } }));
  await page.route('**/api/agent/history/group?**', (route) => {
    expect(new URL(route.request().url()).searchParams.get('key')).toBe('folder:frames');
    return route.fulfill({ json: { title: folders[1].name, runs: [], total: 0 } });
  });
  await page.goto('/?desktop=1#/create');

  const navigation = page.getByRole('navigation', { name: '工作台导航' });
  const prompt = page.locator('.single-composer textarea');
  await prompt.fill('跨视图保留');
  await navigation.getByRole('button', { name: /镜头项目/ }).click();
  await expect(page.getByRole('heading', { name: '镜头项目' })).toBeVisible();
  await expect(navigation.getByRole('button', { name: '任务记录' })).toHaveAttribute('aria-current', 'page');
  await expect(prompt).toBeHidden();
  await page.getByRole('button', { name: '在此文件夹创作' }).first().click();
  await expect(prompt).toBeVisible();
  await expect(prompt).toHaveValue('跨视图保留');
  await expect(page.locator('.single-clip-stage').getByRole('button', { name: /镜头项目/ })).toBeVisible();

  await page.getByRole('button', { name: '收起侧栏' }).click();
  await expect(navigation.getByRole('button', { name: /镜头项目/ })).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole('button', { name: '展开侧栏' })).toHaveAttribute('aria-expanded', 'false');
  await navigation.getByRole('button', { name: '任务记录' }).click();
  await expect(page.getByRole('searchbox', { name: '搜索历史记录' })).toBeVisible();
  expect(errors).toEqual([]);
});

test('Windows studio swaps the central view and switches between creation and director modes', async ({ page }) => {
  await app(page, { chat: true });
  await page.setViewportSize({ width: 920, height: 620 });
  const plan = {
    kind: 'generation_plan', actionId: 'desktop-plan', title: '晨雾短片', status: 'pending', updatedAt: 1,
    remainingCredits: 10,
    shots: [{ index: 0, title: '桥下推镜', mediaType: 'video', duration: 5, credits: 10, prompt: '晨雾中的石桥' }],
  };
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', latestPlan: { ...plan, shots: undefined }, messages: [] },
  }));
  await page.route('**/api/studio-agent/actions/desktop-plan', (route) => route.fulfill({ json: plan }));
  await page.goto('/?desktop=1#/create');
  const navigation = page.getByRole('navigation', { name: '工作台导航' });
  const modeSwitch = page.getByRole('radiogroup', { name: '工作模式' });
  const createMode = modeSwitch.getByRole('radio', { name: '创作' });
  const directorMode = modeSwitch.getByRole('radio', { name: '导演' });
  await expect(createMode).toHaveAttribute('aria-checked', 'true');
  await expect(directorMode).toHaveAttribute('aria-checked', 'false');
  await expect(navigation.getByRole('button', { name: '创作台' })).toHaveCount(0);
  await expect(navigation.getByRole('button', { name: /AI 导演/ })).toHaveCount(0);

  const composer = page.locator('.single-composer');
  const prompt = composer.getByRole('textbox', { name: /提示词/ });
  const welcome = page.getByRole('heading', { name: /(凌晨好|上午好|下午好|晚上好)，Browser User/ });
  await expect(page.locator('.reference-mention-hint')).toHaveCount(0);
  await expect(page.locator('.draft-save-status')).toHaveCount(0);
  const welcomeBox = (await welcome.boundingBox())!;
  expect(welcomeBox.y + welcomeBox.height / 2).toBeLessThan(340);
  const bottom = async (locator: typeof composer) => {
    const rect = (await locator.boundingBox())!;
    return rect.y + rect.height;
  };
  await prompt.fill('保留创作草稿');
  await expect(composer).toBeInViewport();
  expect((await composer.boundingBox())!.y).toBeGreaterThan((await welcome.boundingBox())!.y);
  const idleBottom = await bottom(composer);
  const grip = composer.getByRole('separator', { name: '调整提示词输入框高度' });
  const { x, y, width, height } = (await grip.boundingBox())!;
  const startHeight = (await prompt.boundingBox())!.height;
  await page.mouse.move(x + width / 2, y + height / 2);
  await page.mouse.down();
  await page.mouse.move(x + width / 2, y + height / 2 - 40, { steps: 5 });
  await page.mouse.up();
  expect((await prompt.boundingBox())!.height).toBeGreaterThan(startHeight + 20);
  expect(await bottom(composer)).toBeGreaterThanOrEqual(idleBottom - 2);

  await directorMode.click();
  await expect(directorMode).toHaveAttribute('aria-checked', 'true');
  const agent = page.getByRole('main', { name: 'AI 导演' });
  const agentPrompt = agent.getByRole('textbox', { name: '给 AI 导演发消息' });
  await agentPrompt.fill('保留导演草稿');
  const toggle = agent.getByRole('region', { name: '最新方案' }).getByRole('button', { name: /^最新方案/ });
  await expect(welcome).toBeHidden();
  const agentBottom = await bottom(agent.locator('.agent-composer'));
  expect(agentBottom).toBeGreaterThan(595);
  expect(agentBottom).toBeLessThanOrEqual(620);
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(agent.getByRole('button', { name: /镜头详情.*桥下推镜/ })).toBeVisible();
  await navigation.getByRole('button', { name: '打开资产库' }).click();
  const library = page.getByRole('main', { name: '资产库' });
  await expect(library).toBeVisible();
  expect(Math.abs((await library.boundingBox())!.width - (await page.locator('.workspace-body').boundingBox())!.width)).toBeLessThanOrEqual(1);
  await expect(agentPrompt).toBeHidden();
  await navigation.getByRole('button', { name: '找灵感' }).click();
  await expect(page.getByRole('heading', { name: '找灵感' })).toBeVisible();
  await expect(library).toBeHidden();
  await createMode.click();
  await expect(createMode).toHaveAttribute('aria-checked', 'true');
  await expect(prompt).toHaveValue('保留创作草稿');
  await directorMode.click();
  await expect(agentPrompt).toHaveValue('保留导演草稿');
});

test('Windows studio switches the left rail history and new button with the active mode', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  const run = {
    id: 'rail-creation', idea: '雨后街道的创作任务', creationMode: 'single', taskType: 'text2image',
    mediaType: 'image', status: 'completed', stage: 'completed', createdAt: 1, updatedAt: 1, scenes: [],
  };
  const conversations = [{ id: 'conversation-test', title: 'Long chat', updatedAt: 1 }];
  await page.route('**/api/agent/runs?limit=20', (route) => route.fulfill({ json: [run] }));
  await page.route('**/api/studio-agent/conversations', (route) => route.fulfill({ json: conversations }));
  await page.route('**/api/studio-agent/chat', (route) => {
    const { id } = route.request().postDataJSON();
    conversations.unshift({ id, title: '雨夜短片分镜', updatedAt: 2 });
    return route.fulfill({
      contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' }, body: 'data: [DONE]\n\n',
    });
  });

  await page.goto('/?desktop=1#/create');
  const navigation = page.getByRole('navigation', { name: '工作台导航' });
  const modes = page.getByRole('radiogroup', { name: '工作模式' });
  const recentTasks = navigation.getByRole('list', { name: '最近任务' });
  const recentChats = navigation.getByRole('list', { name: '未归档的会话' });
  const newChat = navigation.getByRole('button', { name: '新建会话' });
  const newCreation = navigation.getByRole('button', { name: '新建创作' });
  const creationPrompt = page.locator('.single-composer').getByRole('textbox', { name: /提示词/ });
  const agent = page.getByRole('main', { name: 'AI 导演' });
  const directorPrompt = agent.getByRole('textbox', { name: '给 AI 导演发消息' });

  await expect(recentTasks.getByText(run.idea)).toBeVisible();
  await expect(newCreation).toHaveText('新建创作');
  await creationPrompt.fill('保留现有创作草稿');
  await modes.getByRole('radio', { name: '导演' }).click();
  await expect(newChat).toHaveText('新建会话');
  // The director mode lists its conversations and the recent tasks beneath them.
  await expect(recentTasks.getByText(run.idea)).toBeVisible();
  await expect(navigation.getByText('项目文件夹', { exact: true })).toHaveCount(0);
  const previousChat = recentChats.getByRole('button', { name: 'Long chat' });
  await expect(previousChat).toHaveAttribute('aria-current', 'true');

  await newChat.click();
  await expect(agent.getByRole('heading', { name: '今天想拍点什么？' })).toBeVisible();
  await expect(previousChat).not.toHaveAttribute('aria-current', 'true');
  await expect(directorPrompt).toHaveValue('');
  await directorPrompt.fill('雨夜短片分镜');
  await agent.getByRole('button', { name: '发送', exact: true }).click();
  const savedChat = recentChats.getByRole('button', { name: '雨夜短片分镜' });
  await expect(savedChat).toHaveAttribute('aria-current', 'true');

  await previousChat.click();
  await expect(agent.getByText('message 259', { exact: true })).toBeVisible();
  await expect(previousChat).toHaveAttribute('aria-current', 'true');
  await navigation.getByRole('button', { name: '打开资产库' }).click();
  await expect(recentChats).toBeVisible();
  await page.keyboard.press('Control+n');
  await expect(agent.getByRole('heading', { name: '今天想拍点什么？' })).toBeVisible();
  await expect(recentChats.getByRole('listitem')).toHaveCount(2);

  await modes.getByRole('radio', { name: '创作' }).click();
  await expect(recentChats).toHaveCount(0);
  await expect(recentTasks.getByText(run.idea)).toBeVisible();
  await expect(creationPrompt).toHaveValue('保留现有创作草稿');
  await newCreation.click();
  await expect(creationPrompt).toHaveValue('');
  expect(errors).toEqual([]);
});

test('Windows director renames, pins and deletes conversations from the rail', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  const conversations = [
    { id: 'conversation-test', title: '最近的会话', updatedAt: 2, pinnedAt: null },
    { id: 'conversation-older', title: '较早的会话', updatedAt: 1, pinnedAt: null as number | null },
  ];
  const older = conversations[1];
  const path = '**/api/studio-agent/conversations/conversation-older';
  await page.route('**/api/studio-agent/conversations', (route) => route.fulfill({
    json: [...conversations].sort((a, b) => (b.pinnedAt ?? 0) - (a.pinnedAt ?? 0) || b.updatedAt - a.updatedAt),
  }));
  await page.route(path + '?limit=50', (route) => route.fulfill({ json: { ...older, messages: [] } }));
  await page.route(path, (route) => {
    if (route.request().method() === 'DELETE') {
      conversations.splice(conversations.indexOf(older), 1);
      return route.fulfill({ json: { deleted: true } });
    }
    expect(route.request().method()).toBe('PATCH');
    const { title, pinned } = route.request().postDataJSON();
    if (title !== undefined) older.title = title;
    if (pinned !== undefined) older.pinnedAt = pinned ? 3 : null;
    return route.fulfill({ json: older });
  });

  await page.goto('/?desktop=1#/create');
  const director = page.getByRole('radio', { name: '导演' });
  await director.click();
  const list = page.getByRole('list', { name: '未归档的会话' });
  const olderRow = list.getByRole('listitem').filter({ hasText: '较早的会话' });
  const menu = page.getByRole('menu', { name: '会话操作' });
  await olderRow.hover();
  await olderRow.getByRole('button', { name: '会话操作' }).click();
  await menu.getByRole('menuitem', { name: '置顶', exact: true }).click();
  await expect(list.getByRole('listitem').first()).toHaveAttribute('data-pinned', 'true');
  await expect(list.getByRole('listitem').first()).toContainText('较早的会话');

  await olderRow.click({ button: 'right' });
  await menu.getByRole('menuitem', { name: '重命名' }).click();
  const rename = list.getByRole('textbox', { name: '重命名会话' });
  await expect(rename).toBeFocused();
  await rename.fill('  分镜讨论  ');
  await rename.press('Enter');
  const renamedChat = list.getByRole('button', { name: '分镜讨论' });
  await expect(renamedChat).toBeVisible();

  await page.reload();
  await director.click();
  await expect(list.getByRole('listitem').first()).toContainText('分镜讨论');
  await renamedChat.click({ button: 'right' });
  await menu.getByRole('menuitem', { name: '取消置顶' }).click();
  await expect(list.getByRole('listitem').first()).toContainText('最近的会话');
  await renamedChat.click();
  await expect(renamedChat).toHaveAttribute('aria-current', 'true');
  await renamedChat.click({ button: 'right' });
  await menu.getByRole('menuitem', { name: '删除', exact: true }).click();
  await expect(renamedChat).toBeVisible();
  await menu.getByRole('menuitem', { name: '确认删除' }).click();
  await expect(renamedChat).toHaveCount(0);
  await expect(page.getByRole('main', { name: 'AI 导演' }).getByRole('heading', { name: '今天想拍点什么？' })).toBeVisible();
  expect(errors).toEqual([]);
});

test('Windows director groups short conversation titles by folder and moves them between folders', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  const folders = [{ key: 'folder:drama', name: '短剧', runCount: 0 }, { key: 'folder:unfiled', name: '默认', runCount: 0, system: true }];
  const long = '现在你用预设，做一个一分钟的小剧场视频';
  const conversations: Record<string, unknown>[] = [
    { id: 'conversation-test', title: long, updatedAt: 9, folderKey: 'folder:unfiled' },
    { id: 'conversation-drama', title: '雨夜追车', updatedAt: 8, folderKey: 'folder:drama', folderName: '短剧' },
    ...Array.from({ length: 6 }, (_, index) => ({ id: `conversation-${index}`, title: `想法 ${index + 1}`, updatedAt: 7 - index, folderKey: 'folder:unfiled' })),
  ];
  await page.route('**/api/agent/folders', (route) => {
    if (route.request().method() === 'POST') {
      const folder = { key: 'folder:new', name: route.request().postDataJSON().name, runCount: 0 };
      folders.unshift(folder);
      return route.fulfill({ status: 201, json: folder });
    }
    return route.fulfill({ json: { folders } });
  });
  await page.route('**/api/studio-agent/conversations', (route) => route.fulfill({ json: conversations }));
  await page.route('**/api/studio-agent/conversations/conversation-test', (route) => {
    Object.assign(conversations[0], route.request().postDataJSON());
    return route.fulfill({ json: conversations[0] });
  });

  await page.goto('/?desktop=1#/create');
  await page.getByRole('radio', { name: '导演' }).click();
  const rail = page.getByRole('navigation', { name: '工作台导航' });
  const unfiled = rail.getByRole('list', { name: '默认的会话' });
  const drama = rail.getByRole('list', { name: '短剧的会话' });
  const chat = rail.getByRole('button', { name: long });
  await expect(chat).toHaveText('现在你用预设，做一个…');
  await expect(chat).toHaveAttribute('title', long);
  await expect(drama.getByRole('listitem')).toHaveText(['雨夜追车']);
  await expect(unfiled.getByRole('listitem')).toHaveCount(6);
  await unfiled.getByRole('button', { name: '显示全部 7 个' }).click();
  await expect(unfiled.getByRole('button', { name: '想法 6' })).toBeVisible();
  await page.screenshot({ path: 'test-results/desktop-rail-folders.png' });

  const menu = page.getByRole('menu', { name: '会话操作' });
  await chat.click({ button: 'right' });
  await menu.getByRole('menuitem', { name: '移动到文件夹' }).click();
  await expect(menu.getByRole('menuitemradio', { name: '默认' })).toHaveAttribute('aria-checked', 'true');
  await page.screenshot({ path: 'test-results/desktop-rail-move.png' });
  await menu.getByRole('menuitemradio', { name: '短剧' }).click();
  await expect(drama.getByRole('button', { name: long })).toBeVisible();
  await expect(unfiled.getByRole('button', { name: long })).toHaveCount(0);

  await chat.click({ button: 'right' });
  await menu.getByRole('menuitem', { name: '移动到文件夹' }).click();
  await menu.getByRole('menuitem', { name: '新建文件夹' }).click();
  await rail.getByRole('textbox', { name: '文件夹名称' }).fill('小剧场');
  await page.keyboard.press('Enter');
  await expect(rail.getByRole('list', { name: '小剧场的会话' }).getByRole('button', { name: long })).toBeVisible();

  // The history panel uses the same folders and their current names, without the empty ones.
  const director = page.getByRole('main', { name: 'AI 导演' });
  await director.getByRole('button', { name: /历史/ }).first().click();
  await expect(director.locator('.agent-history-folder')).toHaveText(['小剧场1', '短剧1', '默认6']);

  const toggle = rail.getByRole('button', { name: '短剧，1 个会话' });
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect(drama).toHaveCount(0);
  await page.reload();
  await page.getByRole('radio', { name: '导演' }).click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  expect(errors).toEqual([]);
});

test('Windows studio keeps settings and credits at the foot and scrolls recent tasks below folders', async ({ page }) => {
  await app(page);
  await page.setViewportSize({ width: 920, height: 620 });
  const runs = Array.from({ length: 20 }, (_, index) => ({
    id: `desktop-run-${index}`, idea: `本地预览任务 ${index + 1}`, creationMode: 'single',
    taskType: 'text2video', mediaType: 'video', status: 'completed', createdAt: 20 - index, updatedAt: 20 - index,
  }));
  await page.route('**/api/agent/runs?limit=20', (route) => route.fulfill({ json: runs }));
  await page.goto('/?desktop=1#/create');
  const navigation = page.getByRole('navigation', { name: '工作台导航' });
  const folders = navigation.getByRole('region', { name: '项目文件夹' });
  const recent = navigation.getByRole('list', { name: '最近任务' });
  const settings = navigation.getByRole('button', { name: '设置', exact: true });
  const credits = navigation.getByRole('button', { name: /积分中心/ });
  await expect(credits).toBeInViewport();
  await expect(settings).toBeInViewport();
  await expect(page.getByRole('banner').getByRole('button', { name: /设置|积分/ })).toHaveCount(0);
  await expect(recent.getByRole('listitem')).toHaveCount(20);
  await expect(recent.locator('.dt-rail-project strong').first()).toHaveCSS('font-weight', '400');
  await expect(recent.locator('.dt-rail-project strong').first()).toHaveCSS('font-size', '14px');
  await expect(recent.locator('.dt-rail-project small').first()).toHaveCSS('font-weight', '400');
  await expect(recent.locator('.dt-rail-project small').first()).toHaveCSS('font-size', '12px');
  expect((await folders.boundingBox())!.y).toBeLessThan((await recent.boundingBox())!.y);
  await recent.hover();
  await page.mouse.wheel(0, 1400);
  await expect(recent.getByRole('button', { name: /本地预览任务 20/ })).toBeInViewport();
  await expect(credits).toBeInViewport();
  await page.keyboard.press('Control+,');
  const panel = navigation.getByRole('region', { name: '桌面设置' });
  await expect(panel.getByRole('button', { name: '账号与偏好' })).toBeVisible();
  expect((await panel.boundingBox())!.x).toBeGreaterThanOrEqual(0);
  await panel.getByRole('button', { name: '深色模式' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await panel.getByRole('button', { name: /服务器连接/ }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(settings).toHaveAttribute('aria-expanded', 'false');
});

test('Windows studio collapses and expands sidebar sections with persistence', async ({ page }) => {
  await app(page);
  await page.setViewportSize({ width: 920, height: 620 });
  const folders = [
    { key: 'folder:unfiled', name: '未归档', runCount: 2, system: true },
    { key: 'folder:frames', name: '镜头项目', runCount: 1 },
  ];
  const runs = [
    {
      id: 'desktop-recent-1',
      idea: '雨后霓虹长镜头',
      creationMode: 'single',
      taskType: 'text2video',
      mediaType: 'video',
      status: 'completed',
      createdAt: 10,
      updatedAt: 10,
    },
  ];
  await page.route('**/api/agent/folders', (route) => route.fulfill({ json: { folders } }));
  await page.route('**/api/agent/runs?limit=20', (route) => route.fulfill({ json: runs }));
  await page.goto('/?desktop=1#/create');

  const navigation = page.getByRole('navigation', { name: '工作台导航' });
  const folderToggle = navigation.getByRole('button', { name: '项目文件夹' });
  const recentToggle = navigation.getByRole('button', { name: '最近任务' });

  await expect(folderToggle).toHaveAttribute('aria-expanded', 'true');
  await expect(recentToggle).toHaveAttribute('aria-expanded', 'true');
  await expect(navigation.locator('#dt-folder-list')).toBeVisible();
  await expect(navigation.locator('#dt-recent-list')).toBeVisible();

  await folderToggle.click();
  await expect(folderToggle).toHaveAttribute('aria-expanded', 'false');
  await expect(navigation.locator('#dt-folder-list')).toHaveCount(0);
  await expect(navigation.locator('#dt-recent-list')).toBeVisible();

  await recentToggle.click();
  await expect(recentToggle).toHaveAttribute('aria-expanded', 'false');
  await expect(navigation.locator('#dt-recent-list')).toHaveCount(0);

  await page.reload();
  await expect(folderToggle).toHaveAttribute('aria-expanded', 'false');
  await expect(recentToggle).toHaveAttribute('aria-expanded', 'false');
  await expect(navigation.locator('#dt-folder-list')).toHaveCount(0);
  await expect(navigation.locator('#dt-recent-list')).toHaveCount(0);

  await folderToggle.click();
  await recentToggle.click();
  await expect(folderToggle).toHaveAttribute('aria-expanded', 'true');
  await expect(recentToggle).toHaveAttribute('aria-expanded', 'true');
  await expect(navigation.locator('#dt-folder-list')).toBeVisible();
  await expect(navigation.locator('#dt-recent-list')).toBeVisible();
});

test('Windows studio keeps long app versions inside their settings row', async ({ page }) => {
  await app(page);
  await page.setViewportSize({ width: 920, height: 620 });
  const version = '1.1.0-workspace-layout-preview-' + '1234567890'.repeat(8);
  await page.addInitScript((versionName) => {
    Object.assign(window, { __DREAMINA_DESKTOP_INFO__: { versionName } });
  }, version);
  await page.goto('/?desktop=1#/create');
  await page.getByRole('button', { name: '设置', exact: true }).click();

  const panel = page.getByRole('region', { name: '桌面设置' });
  await panel.getByRole('combobox', { name: '界面字号' }).selectOption('120');
  const update = panel.getByRole('button', { name: /检查更新/ });
  const versionLine = update.getByText(`v${version}`, { exact: true });
  await expect(versionLine).toHaveAttribute('title', `v${version}`);
  const layout = await panel.evaluate((element) => {
    const rows = Array.from(element.querySelectorAll('.dt-menu-item')).map((row) => row.getBoundingClientRect());
    const updateLabel = element.querySelector('.dt-settings-update > span')!;
    const version = element.querySelector('.dt-settings-version')!;
    const menu = element.getBoundingClientRect();
    return {
      withinViewport: menu.left >= 0 && menu.right <= innerWidth && menu.top >= 0 && menu.bottom <= innerHeight,
      rowsOverlap: rows.some((row, index) => index > 0 && row.top < rows[index - 1].bottom),
      singleLineLabel: updateLabel.getBoundingClientRect().height <= parseFloat(getComputedStyle(updateLabel).lineHeight) + 1,
      versionTruncates: version.scrollWidth > version.clientWidth && getComputedStyle(version).textOverflow === 'ellipsis',
    };
  });
  expect(layout).toEqual({ withinViewport: true, rowsOverlap: false, singleLineLabel: true, versionTruncates: true });
});

test('Windows studio changes and restores the interface text size without changing the font family', async ({ page }) => {
  await app(page);
  await page.setViewportSize({ width: 920, height: 620 });
  await page.addInitScript(() => localStorage.setItem('dreamina_desktop_font', 'song'));
  await page.goto('/?desktop=1#/create');
  const workspace = page.locator('.workspace-shell');
  const settings = page.getByRole('button', { name: '设置', exact: true });
  const size = page.getByRole('combobox', { name: '界面字号' });
  const navigation = page.getByRole('navigation', { name: '工作台导航' }).getByRole('button', { name: '任务记录', exact: true });
  const prompt = page.locator('.single-composer').getByRole('textbox', { name: /提示词/ });
  await settings.click();
  await expect(size).toHaveValue('100');
  await expect(navigation).toHaveCSS('font-size', '14px');
  await expect(prompt).toHaveCSS('font-size', '15px');
  const originalFamily = await prompt.evaluate((element) => getComputedStyle(element).fontFamily);
  await expect(workspace).not.toHaveCSS('font-family', /SimSun/);
  await size.selectOption('90');
  await expect(navigation).toHaveCSS('font-size', '12.6px');
  await size.selectOption('110');
  await expect(navigation).toHaveCSS('font-size', '15.4px');
  await size.selectOption('120');
  await expect(navigation).toHaveCSS('font-size', '16.8px');
  await expect(prompt).toHaveCSS('font-size', '18px');
  await expect(prompt).toHaveCSS('font-family', originalFamily);

  await page.reload();
  await expect(navigation).toHaveCSS('font-size', '16.8px');
  await expect(page.getByRole('button', { name: '生成', exact: true })).toBeInViewport();
  await settings.click();
  await expect(size).toHaveValue('120');

  await page.goto('/?desktop=0#/create');
  await expect(workspace).not.toHaveClass(/dt-workspace/);
  await expect(page.locator('html')).toHaveCSS('font-size', '16px');
});

test('Windows studio keeps missing-input hints on the compact composer toolbar', async ({ page }) => {
  await app(page);
  await page.setViewportSize({ width: 920, height: 620 });
  await page.goto('/?desktop=1#/create');
  const composer = page.locator('.single-composer');
  await composer.getByRole('textbox', { name: /提示词/ }).fill('从古桥上俯拍清晨的水面');
  expect((await composer.boundingBox())!.height).toBeLessThan(175);

  await (await openTaskTypes(page)).getByRole('tab', { name: '图生视频' }).click();
  await expect(page.getByRole('button', { name: '任务类型：图生视频' })).toBeVisible();
  await expect(page.getByRole('dialog', { name: '选择任务类型' })).toHaveCount(0);
  const toolbar = composer.locator('.single-composer-toolbar');
  const blockerText = '请先上传该任务需要的输入图片';
  const submit = toolbar.getByRole('button', { name: '生成', exact: true });
  await expect(composer.getByText(blockerText)).toHaveCount(0);
  await expect(submit).not.toHaveAttribute('disabled', '');
  await expect(submit).toHaveAttribute('aria-disabled', 'true');

  const btnBox = (await submit.boundingBox())!;
  await page.mouse.click(btnBox.x + btnBox.width / 2, btnBox.y + btnBox.height / 2);
  const blockerPopover = toolbar.getByRole('alert');
  await expect(blockerPopover).toHaveText(blockerText);
  const popoverBox = (await blockerPopover.boundingBox())!;
  const submitBox = (await submit.boundingBox())!;
  expect(popoverBox.y + popoverBox.height).toBeLessThan(submitBox.y);

  await (await openTaskTypes(page)).getByRole('tab', { name: '全能参考' }).click();
  await expect(composer.getByRole('alert')).toHaveCount(0);
  await expect(composer.locator('.single-dropdown-control.is-model')).toHaveCount(0);
  await expect(composer.locator('.single-params-control')).toHaveCount(0);
  await page.setViewportSize({ width: 760, height: 620 });

  const toolbarMetrics = await toolbar.evaluate((node) => {
    const controls = [
      node.querySelector('.single-reference-group'),
      node.querySelector('.single-submit-button'),
    ].filter(Boolean) as HTMLElement[];
    const rects = controls.map((el) => el.getBoundingClientRect());
    const centers = rects.map((r) => r.top + r.height / 2);
    return {
      count: rects.length,
      centerSpread: Math.max(...centers) - Math.min(...centers),
      overlaps: rects.some((r, i) => i > 0 && r.left < rects[i - 1].right - 1),
    };
  });
  expect(toolbarMetrics.count).toBe(2);
  expect(toolbarMetrics.centerSpread).toBeLessThanOrEqual(4);
  expect(toolbarMetrics.overlaps).toBe(false);
  await expect(toolbar.locator('.single-reference-trigger .composer-studio-icon')).toHaveCount(3);

  const foot = page.locator('.dt-composer-foot');
  const footMetrics = await foot.evaluate((node) => {
    const controls = [
      node.querySelector('.dt-task-type'),
      node.querySelector('.folder-picker'),
      node.querySelector('.single-dropdown-control.is-model'),
      node.querySelector('.single-params-control'),
      node.querySelector('.single-composer-clear'),
    ].filter(Boolean) as HTMLElement[];
    const rects = controls.map((el) => el.getBoundingClientRect());
    const centers = rects.map((r) => r.top + r.height / 2);
    const paramsRect = node.querySelector('.single-params-control')?.getBoundingClientRect();
    return {
      count: rects.length,
      centerSpread: Math.max(...centers) - Math.min(...centers),
      paramsWidth: paramsRect ? paramsRect.width : 0,
      overlaps: rects.some((r, i) => i > 0 && r.left < rects[i - 1].right - 1),
    };
  });
  expect(footMetrics.count).toBe(5);
  expect(footMetrics.centerSpread).toBeLessThanOrEqual(4);
  expect(footMetrics.paramsWidth).toBeLessThanOrEqual(44);
  expect(footMetrics.overlaps).toBe(false);
  // Every task type stays reachable: the menu fits the window and the cat never covers a row.
  const taskTypes = await openTaskTypes(page);
  const taskTypesBox = (await taskTypes.boundingBox())!;
  expect(taskTypesBox.x).toBeGreaterThanOrEqual(8);
  expect(taskTypesBox.y).toBeGreaterThanOrEqual(0);
  expect(taskTypesBox.y + taskTypesBox.height).toBeLessThanOrEqual(620);
  await taskTypes.getByRole('tab', { name: '智能多帧' }).click({ trial: true });
  await page.keyboard.press('Escape');
  await expect(taskTypes).toHaveCount(0);

  await expect(foot.locator('.single-dropdown-control.is-model .single-dropdown-trigger strong')).toBeVisible();
  await expect(foot.locator('.single-params-control .composer-studio-icon')).toBeVisible();

  await foot.locator('.single-params-control .single-dropdown-trigger').click();
  const paramsDialog = foot.getByRole('dialog', { name: '生成参数' });
  await expect(paramsDialog).toBeVisible();
  const paramsBox = (await paramsDialog.boundingBox())!;
  expect(paramsBox.x).toBeGreaterThanOrEqual(8);
  expect(paramsBox.x + paramsBox.width).toBeLessThanOrEqual(760 - 8);
  expect(paramsBox.y).toBeGreaterThanOrEqual(0);
  expect(paramsBox.y + paramsBox.height).toBeLessThanOrEqual(620);

  await foot.locator('.single-dropdown-control.is-model .single-dropdown-trigger').click();
  const modelMenu = foot.locator('.single-choice-menu');
  await expect(modelMenu).toBeVisible();
  const modelBox = (await modelMenu.boundingBox())!;
  expect(modelBox.x).toBeGreaterThanOrEqual(8);
  expect(modelBox.x + modelBox.width).toBeLessThanOrEqual(760 - 8);
});

async function desktopSessionFixture(page: Page, legacy = false) {
  const { errors } = await app(page, { signedOut: true });
  const received: string[] = [];
  const routeHeaders = new Set<string>();
  let active = 'A';
  const switches: string[] = [];
  await page.exposeFunction('changedServer', (id: string) => { active = id; switches.push(id); });
  await page.addInitScript((legacy) => {
    const host = window as unknown as Record<string, unknown>;
    const presets = ['A', 'B'].map((id, index) => ({
      id, label: '测试服务' + id, serverUrl: 'http://127.0.0.1:' + (34781 + index), apiPrefix: '/api',
    }));
    const config = () => {
      const chosen = presets.find(p => p.id === localStorage.getItem('qa-server')) || presets[0];
      // The current legacy server A is direct, while its preset routes via /api.
      if (legacy) return { ...chosen, apiPrefix: chosen.id === 'A' ? '' : '/api', presets, platform: 'macos', autoCheckUpdates: false };
      return { ...chosen, presets, routeId: 'route-' + chosen.id, platform: 'windows', autoCheckUpdates: false };
    };
    host.__DREAMINA_DESKTOP__ = true;
    // WebView2 injects startup information again on reload. The RPC is current.
    host.__DREAMINA_DESKTOP_INFO__ = { ...config(), ...presets[0], routeId: legacy ? undefined : 'route-A' };
    host.chrome = { webview: {
      async postMessage(raw: string) {
        const msg = JSON.parse(raw);
        if (msg.method === 'server:setConfig') {
          const selected = presets.find(p => p.serverUrl === msg.params.serverUrl)!;
          localStorage.setItem('qa-server', selected.id);
          await (host.changedServer as (id: string) => Promise<void>)(selected.id);
        }
        const receive = host.__dreaminaDesktopReceive as (payload: unknown) => void;
        if (msg.method === 'server:probe') {
          const result = { ...config(), ok: true };
          host.finishProbe = () => receive({ id: msg.id, result });
          return;
        }
        queueMicrotask(() => receive({ id: msg.id, result: config() }));
      },
    } };
  }, legacy);
  await page.route('**/api/**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const token = request.headers().authorization;
    if (token || path === '/api/auth/login') routeHeaders.add(request.headers()['x-dreamina-route'] || '');
    if (token && token !== 'Bearer token-' + active) {
      received.push(path);
      return route.fulfill({ status: 401, json: { detail: '登录已过期' } });
    }
    if (path === '/api/auth/login' || path === '/api/auth/refresh') {
      return route.fulfill({ json: { token: 'token-' + active, user } });
    }
    return route.fallback();
  });
  const prompt = page.locator('.single-composer textarea').first();
  async function login() {
    await page.locator('.dt-auth input[type="email"]').fill(user.email);
    await page.locator('.dt-auth input[type="password"]').fill('test-pass-1');
    await page.locator('.dt-auth-submit').click();
    await expect(prompt).toBeEnabled();
  }
  async function selectServer(id: string) {
    await page.getByRole('button', { name: '设置', exact: true }).click();
    await page.getByRole('button', { name: /服务器连接/ }).click();
    await page.getByRole('button', { name: new RegExp('测试服务' + id) }).click();
    await page.getByRole('button', { name: /保存并切换|确认使用/ }).click();
  }
  async function changeServer(id: string) {
    await selectServer(id);
    await expect(page.locator('.dt-auth-submit')).toBeVisible();
    await expect.poll(() => active).toBe(id);
  }
  return { prompt, login, changeServer, selectServer, switches, received, routeHeaders, errors };
}

test('legacy desktop allows initial setup, then requires exit before changing a used server', async ({ page }) => {
  const { login, changeServer, selectServer, switches, errors } = await desktopSessionFixture(page, true);
  await page.goto('/#/login');
  await Promise.all([page.waitForEvent('load'), changeServer('B')]);
  await login();
  await selectServer('A');
  await expect.soft(page.getByRole('alert')).toContainText('完全退出客户端');
  expect(switches).toEqual(['B']);
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('button', { name: '退出登录' }).click();
  await expect(page.locator('.dt-auth-submit')).toBeVisible();
  await page.reload();
  await selectServer('A');
  await expect(page.getByRole('alert')).toContainText('完全退出客户端');
  expect(switches).toEqual(['B']);
  expect(errors).toEqual([]);
});

for (const disabled of ['before login', 'on reload']) {
  test('legacy desktop blocks a prefix change after failed login with session storage disabled ' + disabled, async ({ page }) => {
    const { selectServer, switches, errors } = await desktopSessionFixture(page, true);
    const disableStorage = () => page.addInitScript(() => Object.defineProperty(window, 'sessionStorage', { value: undefined }));
    if (disabled === 'before login') await disableStorage();
    await page.route('**/api/auth/login', route => route.fulfill({ status: 401, json: { detail: '测试登录失败' } }));
    await page.goto('/#/login');
    await page.locator('.dt-auth input[type="email"]').fill(user.email);
    await page.locator('.dt-auth input[type="password"]').fill('test-pass-1');
    await page.locator('.dt-auth-submit').click();
    await expect(page.getByText('测试登录失败')).toBeVisible();
    if (disabled === 'on reload') await disableStorage();
    await page.reload();
    await selectServer('A');
    await expect.soft(page.getByRole('alert')).toContainText('完全退出客户端');
    expect(switches).toEqual([]);
    expect(errors).toEqual([]);
  });
}

test('desktop switches the proxy without sending the old login or sharing a draft with a matching user id', async ({ page }) => {
  const { prompt, login, changeServer, received, routeHeaders, errors } = await desktopSessionFixture(page);
  await page.goto('/?desktop=1#/login');
  await login();
  await prompt.fill('只在服务A中保留的草稿');
  await expect.poll(() => page.evaluate(() => JSON.stringify(localStorage).includes('只在服务A中保留的草稿'))).toBe(true);
  await changeServer('B');
  expect.soft(received).toEqual([]);
  await login();
  await expect.soft(prompt).toHaveValue('', { timeout: 2000 });
  await prompt.fill('只在服务B中保留的草稿');
  await changeServer('A');
  await login();
  await expect(prompt).toHaveValue('只在服务A中保留的草稿');
  expect([...routeHeaders].sort()).toEqual(['route-A', 'route-B']);
  expect(received).toEqual([]);
  expect(errors).toEqual([]);
});

test('a delayed desktop connection check cannot undo a newer server selection', async ({ page }) => {
  await desktopSessionFixture(page);
  await page.goto('/?desktop=1#/login');
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('button', { name: /服务器连接/ }).click();
  const check = page.getByRole('button', { name: '测试连接' });
  const field = page.locator('.server-sheet-field input');
  await expect(field).toHaveValue('http://127.0.0.1:34781');
  await check.click();
  await page.getByRole('button', { name: /测试服务B/ }).click();
  await page.evaluate(() => (window as unknown as { finishProbe(): void }).finishProbe());
  await expect(check).toBeEnabled();
  await expect(field).toHaveValue('http://127.0.0.1:34782', { timeout: 1000 });
});

test('a matching user id on another desktop server cannot inherit searches or submit a stale folder', async ({ page }) => {
  const { prompt, login, changeServer, errors } = await desktopSessionFixture(page);
  const searches: string[] = [];
  const folders: string[] = [];
  await page.route('**/api/inspiration/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/config')) return route.fulfill({
      json: { searchAvailable: true, themes: ['general', 'zzz'], analysisAvailable: true },
    });
    if (url.pathname.endsWith('/search')) {
      searches.push(route.request().headers()['x-dreamina-route'] + ':' + url.searchParams.get('q'));
    }
    return route.fulfill({ json: [] });
  });
  await page.route('**/api/agent/folders', route => route.request().headers()['x-dreamina-route'] === 'route-B'
    ? route.fulfill({ status: 503, json: { detail: '临时不可用' } })
    : route.fulfill({ json: { folders: [
      { key: 'folder:unfiled', name: '未归档', runCount: 0, system: true },
      { key: 'folder:only-A', name: '本地项目A', runCount: 0 },
    ] } }));
  await page.route('**/api/agent/history/group?**', route => route.fulfill({ json: { title: '本地项目A', runs: [], total: 0 } }));
  await page.route('**/api/agent/runs', route => {
    if (route.request().method() === 'POST') folders.push(route.request().postDataJSON().folderKey || '');
    return route.fallback();
  });
  const open = async () => {
    await page.getByRole('button', { name: '找灵感', exact: true }).click();
    await expect(page.getByRole('button', { name: '通用短片' })).toBeVisible();
  };
  const field = page.getByLabel('角色或关键词');
  await page.goto('/?desktop=1#/login');
  await login();
  await open();
  await field.fill('合成关键词A');
  await page.getByRole('button', { name: '关注关键词' }).click();
  await expect.poll(() => searches).toContain('route-A:合成关键词A');
  await page.getByRole('button', { name: '关闭找灵感' }).click();
  await page.getByRole('navigation', { name: '工作台导航' }).getByRole('button', { name: /本地项目A/ }).click();
  await page.getByRole('button', { name: '在此文件夹创作' }).first().click();
  await expect(page.locator('.single-clip-stage').getByRole('button', { name: /本地项目A/ })).toBeVisible();
  await changeServer('B');
  await login();
  await open();
  await expect.soft(field).toHaveValue('', { timeout: 1000 });
  await page.getByRole('button', { name: '关闭找灵感' }).click();
  await prompt.fill('在新服务创作');
  await page.locator('.single-submit-button').click();
  await expect.poll(() => folders.length).toBe(1);
  expect.soft(folders).toEqual(['']);
  expect(searches.some(search => search.startsWith('route-B:'))).toBe(false);
  expect(errors).toEqual([]);
});

test('Windows studio checks and applies local frontend updates without restart', async ({ page }) => {
  await app(page, { signedOut: true });
  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify({
      ...session, desktopEndpoint: JSON.stringify([window.location.origin, '/api']),
    }));
    const rpcCalls: Array<{ method: string; params: Record<string, unknown> }> = [];
    (window as unknown as Record<string, unknown>).__LOCAL_UPDATE_RPC__ = rpcCalls;
    (window as unknown as Record<string, unknown>).__DREAMINA_DESKTOP__ = true;
    (window as unknown as Record<string, unknown>).__DREAMINA_DESKTOP_INFO__ = {
      platform: 'windows',
      arch: 'x64',
      versionName: '1.1.0-local-preview',
      versionCode: 2,
      webVersion: 0,
      localDevAvailable: true,
      localWebLabel: '',
      serverUrl: window.location.origin,
      apiPrefix: '/api',
      autoCheckUpdates: false,
    };
    (window as unknown as Record<string, unknown>).chrome = {
      webview: {
        postMessage(raw: string) {
          const msg = JSON.parse(raw);
          if (msg.method) {
            rpcCalls.push({ method: msg.method, params: msg.params || {} });
          }
          let result: unknown = { ok: true };
          if (msg.method === 'app:getInfo' || msg.method === 'server:getConfig') {
            result = (window as unknown as Record<string, unknown>).__DREAMINA_DESKTOP_INFO__;
          } else if (msg.method === 'desktop:getShortcutStatus') {
            result = { desktopExists: false, startMenuExists: false };
          } else if (msg.method === 'localUpdate:check') {
            result = {
              available: true,
              hasUpdate: true,
              shortHash: 'abc12345',
              label: '本地热更 abc12345',
              fingerprint: 'a'.repeat(64),
              revision: 1,
              built: true,
            };
          } else if (msg.method === 'localUpdate:apply') {
            result = { applied: true, shortHash: 'abc12345', label: '本地热更 abc12345', revision: 1 };
          }
          queueMicrotask(() => {
            const receive = (window as unknown as Record<string, (payload: unknown) => void>).__dreaminaDesktopReceive;
            receive?.({ id: msg.id, result });
          });
        },
      },
    };
  }, auth);

  await page.goto('/?desktop=1#/create');
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('button', { name: /检查更新/ }).click();

  await expect.poll(async () => page.evaluate(() => (
    (window as unknown as Record<string, Array<{ method: string; params: Record<string, unknown> }>>).__LOCAL_UPDATE_RPC__
      .filter((entry) => entry.method.startsWith('localUpdate:'))
  ))).toEqual([
    { method: 'localUpdate:check', params: { allowBuild: true } },
    { method: 'localUpdate:apply', params: { hash: '#/create' } },
  ]);
});

test('Windows studio shows welcome greeting, renders submitted task in main stage, and scrolls up to view history', async ({ page }) => {
  const { errors } = await app(page);
  await page.setViewportSize({ width: 1200, height: 760 });
  const historyRuns = [
    {
      id: 'hist-old', idea: '旧历史任务：湖畔日出', creationMode: 'single', taskType: 'text2video',
      mediaType: 'video', status: 'completed', stage: 'completed', createdAt: 100, updatedAt: 100,
      scenes: [{ status: 'completed' }],
    },
    {
      id: 'hist-newer', idea: '新历史任务：雨夜霓虹', creationMode: 'single', taskType: 'text2video',
      mediaType: 'video', status: 'completed', stage: 'completed', createdAt: 200, updatedAt: 200,
      scenes: [{ status: 'completed' }],
    },
  ];
  await page.route('**/api/agent/runs?limit=20', (route) => route.fulfill({ json: historyRuns }));
  await page.route('**/api/agent/runs', async (route) => {
    const req = route.request();
    if (req.method() === 'POST') {
      const body = req.postDataJSON() as Record<string, unknown>;
      return route.fulfill({
        json: {
          ...body,
          id: 'run-submitted',
          creationMode: 'single',
          taskType: body.taskType || 'text2video',
          mediaType: 'video',
          status: 'queued',
          stage: 'queued',
          progress: 0,
          createdAt: 300,
          updatedAt: 300,
          scenes: [],
        },
      });
    }
    return route.fulfill({ json: historyRuns });
  });
  // The poll adds ?follow_retry=true; an unmatched poll would get the default empty reply.
  await page.route('**/api/agent/runs/run-submitted*', (route) => route.fulfill({
    json: {
      id: 'run-submitted',
      idea: '新提交的晨雾山谷',
      creationMode: 'single',
      taskType: 'text2video',
      mediaType: 'video',
      status: 'queued',
      stage: 'queued',
      progress: 0,
      createdAt: 300,
      updatedAt: 300,
      scenes: [],
    },
  }));

  await page.goto('/?desktop=1#/create');
  const welcomeTitle = page.getByRole('heading', { name: /(凌晨好|上午好|下午好|晚上好)，Browser User/ });
  await expect(welcomeTitle).toBeVisible();
  await expect(page.locator('.dt-welcome').getByText(/Browser User/)).toBeVisible();
  await expect(page.locator('.dt-canvas-tile')).toHaveCount(0);
  await expect(page.locator('.dt-timeline')).toHaveCount(0);
  await expect(page.locator('.dt-welcome-history-hint')).toHaveCount(0);

  const stageScroll = page.locator('.dt-stage-scroll');
  const overflowMetrics = await stageScroll.evaluate((node) => ({
    scrollHeight: node.scrollHeight,
    clientHeight: node.clientHeight,
    scrollTop: node.scrollTop,
  }));
  expect(overflowMetrics.scrollHeight).toBeLessThanOrEqual(overflowMetrics.clientHeight);
  const welcomeBeforeWheel = (await welcomeTitle.boundingBox())!.y;
  await welcomeTitle.hover();
  await page.mouse.wheel(0, -400);
  await page.mouse.wheel(0, 400);
  expect(await stageScroll.evaluate((node) => node.scrollTop)).toBe(0);
  expect((await welcomeTitle.boundingBox())!.y).toBeCloseTo(welcomeBeforeWheel, 0);

  const prompt = page.locator('.single-composer').getByRole('textbox', { name: /提示词/ });
  await prompt.fill('新提交的晨雾山谷');
  await page.getByRole('button', { name: '生成', exact: true }).click();

  const resultPanel = page.locator('.single-result-panel');
  await expect(resultPanel).toBeVisible();
  await expect(resultPanel.getByText('新提交的晨雾山谷')).toBeVisible();
  await expect(welcomeTitle).toHaveCount(0);
  await expect(resultPanel).toBeInViewport();

  await stageScroll.evaluate((node) => {
    node.scrollTop = 0;
    node.dispatchEvent(new Event('scroll'));
  });

  const oldCard = page.locator('.dt-timeline-item', { hasText: '旧历史任务：湖畔日出' });
  const newerCard = page.locator('.dt-timeline-item', { hasText: '新历史任务：雨夜霓虹' });
  await expect(oldCard).toBeInViewport();
  await expect(newerCard).toBeInViewport();
  expect((await oldCard.boundingBox())!.y).toBeLessThan((await newerCard.boundingBox())!.y);
  expect((await newerCard.boundingBox())!.y).toBeLessThan((await resultPanel.boundingBox())!.y);

  const jumpButton = page.getByRole('button', { name: '回到当前任务' });
  await expect(jumpButton).toBeVisible();

  await page.locator('.dt-composer-foot .single-dropdown-control.is-model .single-dropdown-trigger').click();
  const modelMenu = page.locator('.dt-composer-foot .single-choice-menu');
  await expect(modelMenu).toBeVisible();
  const menuBox = (await modelMenu.boundingBox())!;
  const hitsMenuTop = await page.evaluate(
    ({ x, y }) => Boolean(document.elementFromPoint(x, y)?.closest('.single-choice-menu')),
    { x: menuBox.x + menuBox.width / 2, y: menuBox.y + 12 },
  );
  expect(hitsMenuTop).toBe(true);
  await page.keyboard.press('Escape');
  await expect(modelMenu).toHaveCount(0);

  await jumpButton.click();
  await expect(resultPanel).toBeInViewport();
  await expect(jumpButton).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('Windows studio filters failed runs by default and supports sidebar pin, rename, and delete', async ({ page }) => {
  const { errors } = await app(page);
  await page.setViewportSize({ width: 1100, height: 680 });
  const runs = [
    {
      id: 'run-live', idea: '正在生成中的海边长镜头', creationMode: 'single', taskType: 'text2video',
      mediaType: 'video', status: 'generating', stage: 'jimeng_generating', progress: 45, createdAt: 400, updatedAt: 400, scenes: [],
    },
    {
      id: 'run-done', idea: '清晨石桥电影成片', creationMode: 'single', taskType: 'text2video',
      mediaType: 'video', status: 'completed', stage: 'completed', createdAt: 300, updatedAt: 300,
      scenes: [{ status: 'completed' }],
    },
    {
      id: 'run-failed', idea: '已失败的任务记录', creationMode: 'single', taskType: 'text2video',
      mediaType: 'video', status: 'failed', stage: 'failed', createdAt: 200, updatedAt: 200, scenes: [],
    },
    {
      id: 'run-cancelled', idea: '已取消的任务记录', creationMode: 'single', taskType: 'text2video',
      mediaType: 'video', status: 'cancelled', stage: 'cancelled', createdAt: 100, updatedAt: 100, scenes: [],
    },
  ];
  const deletedIds: string[] = [];
  await page.route('**/api/agent/runs?active=true', (route) => route.fulfill({ json: [runs[0]] }));
  await page.route('**/api/agent/runs?limit=20', (route) => route.fulfill({ json: runs }));
  await page.route('**/api/agent/runs/*', async (route) => {
    const req = route.request();
    const id = req.url().split('/').pop() || '';
    if (req.method() === 'DELETE') {
      deletedIds.push(id);
      return route.fulfill({ status: 204, body: '' });
    }
    const found = runs.find((item) => item.id === id);
    return route.fulfill({ json: found || runs[1] });
  });

  await page.goto('/?desktop=1#/create');
  const navigation = page.getByRole('navigation', { name: '工作台导航' });
  const recent = navigation.getByRole('list', { name: '最近任务' });
  const timeline = page.locator('.dt-timeline');

  await expect(recent.getByRole('listitem')).toHaveCount(2);
  await expect(recent.getByRole('button', { name: '正在生成中的海边长镜头' })).toHaveText(/^正在生成中的海边长镜…/);
  await expect(recent.getByText('清晨石桥电影成片')).toBeVisible();
  await expect(recent.getByText('已失败的任务记录')).toHaveCount(0);
  await expect(recent.getByText('已取消的任务记录')).toHaveCount(0);
  await expect(timeline).toHaveCount(0);
  await expect(page.locator('.dt-welcome-history-hint')).toHaveCount(0);

  const filterToggle = navigation.getByRole('button', { name: '显示失败任务' });
  await filterToggle.click();
  await expect(recent.getByRole('listitem')).toHaveCount(4);
  await expect(recent.getByText('已失败的任务记录')).toBeVisible();
  await expect(timeline).toHaveCount(0);
  await navigation.getByRole('button', { name: '隐藏失败任务' }).click();
  await expect(recent.getByRole('listitem')).toHaveCount(2);

  // Pin completed run above the generating run and verify persistence.
  const doneRow = recent.locator('.dt-rail-project-row', { hasText: '清晨石桥电影成片' });
  await doneRow.hover();
  await doneRow.getByRole('button', { name: '任务操作' }).click();
  const menu = page.getByRole('menu', { name: '任务操作' });
  await menu.getByRole('menuitem', { name: '置顶' }).click();
  await expect(recent.locator('.dt-rail-project-row').first()).toHaveAttribute('data-pinned', 'true');
  await expect(recent.locator('.dt-rail-project-row').first()).toContainText('清晨石桥电影成片');

  await page.reload();
  await expect(recent.locator('.dt-rail-project-row').first()).toHaveAttribute('data-pinned', 'true');
  await expect(recent.locator('.dt-rail-project-row').first()).toContainText('清晨石桥电影成片');

  // Rename and verify it updates sidebar, persistence, and active preview.
  const pinnedDoneRow = recent.locator('.dt-rail-project-row').first();
  await pinnedDoneRow.hover();
  await pinnedDoneRow.getByRole('button', { name: '任务操作' }).click();
  await page.getByRole('menu', { name: '任务操作' }).getByRole('menuitem', { name: '重命名' }).click();
  const renameInput = recent.getByRole('textbox', { name: '重命名任务' });
  await renameInput.fill('晨雾成片终版');
  await renameInput.press('Enter');
  await expect(recent.locator('.dt-rail-project-row').first()).toContainText('晨雾成片终版');

  await page.reload();
  await expect(recent.locator('.dt-rail-project-row').first()).toContainText('晨雾成片终版');
  await recent.getByRole('button', { name: /晨雾成片终版/ }).click();
  await expect(page.locator('.single-result-panel .single-section-heading strong')).toHaveText('晨雾成片终版');
  await expect(timeline.getByText('已失败的任务记录')).toHaveCount(0);
  await expect(timeline.getByText('已取消的任务记录')).toHaveCount(0);
  await navigation.getByRole('button', { name: '显示失败任务' }).click();
  await expect(timeline.getByText('已失败的任务记录')).toBeVisible();
  await navigation.getByRole('button', { name: '隐藏失败任务' }).click();
  await expect(timeline.getByText('已失败的任务记录')).toHaveCount(0);

  // In-flight task cannot be deleted; completed task deletes after confirmation.
  const liveRow = recent.locator('.dt-rail-project-row', { hasText: '正在生成中的海边长镜' });
  await liveRow.hover();
  await liveRow.getByRole('button', { name: '任务操作' }).click();
  await expect(page.getByRole('menu', { name: '任务操作' }).getByRole('menuitem', { name: '删除' })).toBeDisabled();
  await page.keyboard.press('Escape');

  const renamedRow = recent.locator('.dt-rail-project-row', { hasText: '晨雾成片终版' });
  await renamedRow.hover();
  await renamedRow.getByRole('button', { name: '任务操作' }).click();
  await page.getByRole('menu', { name: '任务操作' }).getByRole('menuitem', { name: '删除' }).click();
  await page.getByRole('menu', { name: '任务操作' }).getByRole('menuitem', { name: '确认删除' }).click();

  await expect.poll(() => deletedIds).toEqual(['run-done']);
  await expect(recent.getByRole('listitem')).toHaveCount(1);
  await expect(recent.getByText('晨雾成片终版')).toHaveCount(0);
  await expect(page.locator('.single-result-panel')).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('Windows studio collapses uploaded references into a toolbar counter and opens a floating popover', async ({ page }) => {
  const { errors } = await app(page);
  await page.setViewportSize({ width: 1100, height: 680 });
  await page.goto('/?desktop=1#/create');

  const taskTypes = await openTaskTypes(page);
  await taskTypes.getByRole('radiogroup', { name: '生成类型' }).getByRole('radio', { name: '图片' }).click();
  await taskTypes.getByRole('tab', { name: '图生图' }).click();

  const composer = page.locator('.single-composer');
  const beforeHeight = (await composer.boundingBox())!.height;

  const fileInput = composer.locator('.dt-ref-picker input[type="file"]');
  const makeImage = (name: string) => ({ name, mimeType: 'image/png', buffer: png });
  await fileInput.setInputFiles([makeImage('ref-one.png'), makeImage('ref-two.png'), makeImage('ref-three.png')]);

  await expect(page.locator('.single-reference-list')).toHaveCount(0);
  const trigger = composer.locator('.single-reference-trigger').first();
  await expect(trigger).toContainText('3/10');
  const afterHeight = (await composer.boundingBox())!.height;
  expect(Math.abs(afterHeight - beforeHeight)).toBeLessThanOrEqual(4);

  await trigger.click();
  const popover = composer.getByRole('dialog', { name: '已添加的参考图片' });
  await expect(popover).toBeVisible();
  await expect(popover.locator('.dt-ref-item')).toHaveCount(3);
  const addButton = popover.getByRole('button', { name: '继续添加' });
  await expect(addButton).toBeEnabled();

  const popoverBox = (await popover.boundingBox())!;
  expect(popoverBox.x).toBeGreaterThanOrEqual(8);
  expect(popoverBox.y).toBeGreaterThanOrEqual(0);
  expect(popoverBox.x + popoverBox.width).toBeLessThanOrEqual(1100 - 8);
  expect(popoverBox.y + popoverBox.height).toBeLessThanOrEqual(680);

  await fileInput.setInputFiles([makeImage('ref-four.png')]);
  await expect(trigger).toContainText('4/10');
  await expect(popover.locator('.dt-ref-item')).toHaveCount(4);

  await popover.getByRole('button', { name: '移除ref-one.png' }).click();
  await expect(trigger).toContainText('3/10');
  await expect(popover.locator('.dt-ref-item')).toHaveCount(3);

  await page.keyboard.press('Escape');
  await expect(popover).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('Windows studio resizes the left sidebar within bounds and persists width', async ({ page }) => {
  const { errors } = await app(page);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/?desktop=1#/create');

  const navigation = page.getByRole('navigation', { name: '工作台导航' });
  const handle = navigation.getByRole('separator', { name: '调整左侧导航栏宽度' });
  await expect(handle).toBeVisible();

  const initialWidth = (await navigation.boundingBox())!.width;
  expect(initialWidth).toBeGreaterThanOrEqual(224);
  expect(initialWidth).toBeLessThanOrEqual(316);

  const dragBy = async (dx: number) => {
    const box = (await handle.boundingBox())!;
    const startX = box.x + box.width / 2;
    const startY = box.y + box.height / 2;
    await page.mouse.move(startX, startY);
    await page.mouse.down();
    await page.mouse.move(startX + dx, startY, { steps: 6 });
    await page.mouse.up();
  };

  await dragBy(80);
  const widened = (await navigation.boundingBox())!.width;
  expect(widened).toBeGreaterThan(initialWidth + 55);
  expect(widened).toBeLessThanOrEqual(420);

  await dragBy(300);
  expect((await navigation.boundingBox())!.width).toBeLessThanOrEqual(420);

  await dragBy(-400);
  expect((await navigation.boundingBox())!.width).toBeGreaterThanOrEqual(176);

  await dragBy(84);
  const persistedTarget = (await navigation.boundingBox())!.width;
  expect(persistedTarget).toBeGreaterThan(220);

  await page.reload();
  const afterReload = (await navigation.boundingBox())!.width;
  expect(Math.abs(afterReload - persistedTarget)).toBeLessThanOrEqual(4);

  await handle.dblclick();
  await expect.poll(async () => Math.abs((await navigation.boundingBox())!.width - initialWidth)).toBeLessThanOrEqual(4);
  expect(errors).toEqual([]);
});

test('workspace pet quietly wakes after the first paid recharge', async ({ page }) => {
  await app(page);
  await page.clock.install();
  await page.setViewportSize({ width: 390, height: 844 });
  let paid = false;
  await page.route('**/api/billing/me', (route) => route.fulfill({
    json: { balance: 10000, pricing: testPricing, transactions: [], packages: [], workspacePetAwake: paid },
  }));

  await page.goto('/#/create');
  const composer = page.locator('.single-composer');
  const prompt = composer.getByRole('textbox', { name: /提示词/ });
  await prompt.fill('雨后的屋顶');
  const sleepingPet = composer.getByRole('button', { name: '睡着的小猫' });
  const hint = composer.getByText('继续探索将宠物唤醒吧');
  await expect(sleepingPet).toBeVisible();
  const composerBox = (await composer.boundingBox())!;
  const petBox = (await sleepingPet.boundingBox())!;
  expect(petBox.y + petBox.height / 2).toBeLessThan(composerBox.y);
  expect(Math.abs(petBox.y + petBox.height - composerBox.y)).toBeLessThanOrEqual(4);
  await sleepingPet.focus();
  await sleepingPet.press('Enter');
  await expect(hint).toBeVisible();
  await sleepingPet.press('Escape');
  await expect(hint).toHaveCount(0);
  await sleepingPet.click();
  await expect(hint).toHaveCount(0);
  await page.clock.fastForward(900);
  await sleepingPet.click();
  await expect(hint).toBeVisible();
  await expect(sleepingPet).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
  await expect(prompt).toHaveValue('雨后的屋顶');

  paid = true;
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  const awakePet = composer.getByRole('button', { name: '醒着的小猫' });
  await expect(awakePet).toBeVisible();
  await expect(hint).toHaveCount(0);
  await expect(awakePet.locator('.workspace-pet-sprite')).toHaveCSS('animation-name', 'none');
  await awakePet.click();
  await expect(composer.getByText('喵～')).toBeVisible();

  await page.reload();
  await expect(awakePet).toBeVisible();
  await expect(awakePet.locator('.workspace-pet-sprite')).not.toHaveClass(/is-stretching/);
});

test('the pet animates before payment and can be picked up after waking', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await app(page);
  await page.clock.install();
  let paid = false;
  await page.route('**/api/billing/me', (route) => route.fulfill({
    json: { balance: 10000, pricing: testPricing, transactions: [], packages: [], workspacePetAwake: paid },
  }));
  await page.goto('/#/create');
  const composer = page.locator('.single-composer');
  const pet = page.locator('.workspace-pet');
  const sleeping = pet.getByRole('button', { name: '睡着的小猫' });
  const sprite = pet.locator('.workspace-pet-sprite');
  await sleeping.click();
  await expect(sprite).toHaveCSS('animation-name', 'workspace-pet-doze');
  await expect(pet.getByRole('status')).toHaveText('继续探索将宠物唤醒吧');

  paid = true;
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  const awake = pet.getByRole('button', { name: '醒着的小猫' });
  await expect(awake).toBeVisible();
  await expect(sprite).toHaveCSS('animation-name', /workspace-pet-stretch, workspace-pet-idle/);
  await awake.click();
  await expect(pet.getByRole('status')).toHaveText('喵～');
  await expect(sprite).toHaveCSS('animation-name', /workspace-pet-meow, workspace-pet-idle/);
  await awake.click();
  await awake.press('Enter');
  await expect(pet.getByRole('status')).toHaveText('喵～');
  await page.clock.fastForward(900);
  await awake.press('Enter');
  await expect(pet.getByRole('status')).toHaveText('呼噜～');
  await expect(sprite).toHaveCSS('animation-name', /workspace-pet-groom, workspace-pet-idle/);

  const bounds = (await awake.boundingBox())!;
  await page.mouse.move(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
  await page.mouse.down();
  await page.mouse.move(140, 380, { steps: 8 });
  await expect(pet).toHaveAttribute('data-dragging', 'true');
  await expect(pet.locator('.workspace-pet-visual')).toHaveCSS('animation-name', 'workspace-pet-lift');
  await page.mouse.up();
  await expect(pet).not.toHaveAttribute('data-dragging');
  await expect(pet.locator('.workspace-pet-visual')).toHaveCSS('animation-name', 'workspace-pet-hop');
  await expect(pet.getByRole('status')).toBeEmpty();
  const dropped = (await awake.boundingBox())!;
  expect(dropped.x).toBeCloseTo(110, 0);
  expect(dropped.y).toBeCloseTo(358, 0);

  await awake.press('ArrowRight');
  expect((await awake.boundingBox())!.x).toBeCloseTo(dropped.x + 24, 0);
  await awake.press('Home');
  await expect(composer.getByRole('button', { name: '醒着的小猫' })).toBeFocused();
  const idleFrames = await sprite.evaluate((element) => {
    const idle = element.getAnimations().find((animation) => (
      animation instanceof CSSAnimation && animation.animationName === 'workspace-pet-idle'
    ));
    if (!idle) throw new Error('The awake pet has no idle animation');
    idle.pause();
    idle.currentTime = 0;
    const still = getComputedStyle(element).backgroundPositionX;
    idle.currentTime = 2800;
    const moving = getComputedStyle(element).backgroundPositionX;
    idle.currentTime = 3800;
    return { still, moving, settled: getComputedStyle(element).backgroundPositionX };
  });
  expect(idleFrames.moving).not.toBe(idleFrames.still);
  expect(idleFrames.settled).toBe(idleFrames.still);
});

test('the awake pet responds to a tap immediately after a touch drag', async ({ browser, baseURL }) => {
  const context = await browser.newContext({ baseURL, viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  try {
    const page = await context.newPage();
    await app(page);
    await page.route('**/api/billing/me', (route) => route.fulfill({
      json: { balance: 10000, pricing: testPricing, transactions: [], packages: [], workspacePetAwake: true },
    }));
    await page.goto('/#/create');
    const pet = page.locator('.workspace-pet');
    const cat = pet.getByRole('button', { name: '醒着的小猫' });
    const start = (await cat.boundingBox())!;
    const touch = await context.newCDPSession(page);
    await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: start.x + 30, y: start.y + 22 }] });
    await touch.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: 225, y: 260 }] });
    await expect(pet).toHaveAttribute('data-dragging', 'true');
    await touch.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: 108, y: 418 }] });
    await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await expect(pet).not.toHaveAttribute('data-dragging');
    const dropped = (await cat.boundingBox())!;
    expect(dropped.x).toBeCloseTo(78, 0);
    expect(dropped.y).toBeCloseTo(396, 0);
    await cat.tap();
    await expect(pet.getByRole('status')).toHaveText('喵～');
  } finally {
    await context.close();
  }
});

test('registration explains validation errors and submits during the code resend cooldown', async ({ page }) => {
  await app(page, { signedOut: true });
  const challengeId = 'registration-validation-challenge';
  const submissions: unknown[] = [];
  await page.route('**/api/auth/register/code', (route) => route.fulfill({ json: { challengeId, retryAfter: 60 } }));
  await page.route('**/api/auth/register', (route) => {
    submissions.push(route.request().postDataJSON());
    return route.fulfill({ json: auth });
  });

  await page.goto('/#/register');
  await page.getByLabel('姓名 / 昵称').fill(user.name);
  await page.getByLabel('邮箱', { exact: true }).fill(user.email);
  await page.getByRole('button', { name: '获取验证码' }).click();
  await expect(page.getByText(/验证码已发送/)).toBeVisible();
  const password = page.getByPlaceholder('设置至少 8 位密码');
  const confirmation = page.getByPlaceholder('再次输入密码');
  const verificationCode = page.getByPlaceholder('输入 6 位验证码');
  const submit = page.getByRole('button', { name: '注册并进入创作台' });
  await password.fill('Test42');
  await confirmation.fill('Test42');
  await verificationCode.fill('012345');
  await expect(submit).toBeEnabled();
  await submit.click();
  await expect(page.getByRole('alert')).toHaveText('密码至少需要 8 个字符。');
  expect(submissions).toHaveLength(0);

  await password.fill('TestPass42');
  await submit.click();
  await expect(page.getByRole('alert')).toHaveText('两次输入的密码不一致。');
  expect(submissions).toHaveLength(0);

  await confirmation.fill('TestPass42');
  await verificationCode.fill('01234');
  await submit.click();
  await expect(page.getByRole('alert')).toHaveText('请先获取并输入 6 位邮箱验证码。');
  expect(submissions).toHaveLength(0);

  await verificationCode.fill('012345');
  await expect(page.getByRole('button', { name: /^\d+s$/ })).toBeDisabled();
  await submit.click();
  await expect(page).toHaveURL(/#\/create$/);
  expect(submissions).toEqual([{
    name: user.name, email: user.email, password: 'TestPass42', challengeId, verificationCode: '012345',
  }]);
});

test('new registration opens the four-step guide and its inspiration shortcut on mobile', async ({ page }) => {
  const { errors } = await app(page, { signedOut: true });
  await page.setViewportSize({ width: 320, height: 640 });
  await page.route('**/api/auth/register/code', (route) => route.fulfill({ json: { challengeId: 'guide-test-code' } }));
  await page.route('**/api/auth/register', (route) => route.fulfill({ json: auth }));
  await page.route('**/api/inspiration/**', (route) => route.fulfill({
    json: route.request().url().endsWith('/reports') ? [] : { videoAvailable: true },
  }));
  await page.goto('/#/register');
  await page.getByLabel('姓名 / 昵称').fill(user.name);
  await page.getByLabel('邮箱', { exact: true }).fill(user.email);
  await page.getByRole('button', { name: '获取验证码' }).click();
  await expect(page.getByText(/验证码已发送/)).toBeVisible();
  await page.getByPlaceholder('输入 6 位验证码').fill('123456');
  await page.getByPlaceholder('设置至少 8 位密码').fill('browser-test-password');
  await page.getByPlaceholder('再次输入密码').fill('browser-test-password');
  await page.getByRole('button', { name: '注册并进入创作台' }).click();

  const guide = page.getByRole('dialog', { name: '新手引导' });
  await expect(guide.getByRole('heading', { name: '选模型，写下第一幕' })).toBeVisible();
  await page.reload();
  await expect(guide.getByText('第 1 步 / 共 4 步')).toBeVisible();
  await guide.getByRole('button', { name: '下一步' }).click();
  await expect(guide.getByRole('heading', { name: '确认积分，再点生成' })).toBeVisible();
  await guide.getByRole('button', { name: '下一步' }).click();
  await expect(guide.getByRole('heading', { name: '让 AI 导演帮你分镜' })).toBeVisible();
  await guide.getByRole('button', { name: '上一步' }).click();
  await expect(guide.getByText('第 2 步 / 共 4 步')).toBeVisible();
  await guide.getByRole('button', { name: '下一步' }).click();
  await guide.getByRole('button', { name: '下一步' }).click();
  await expect(guide.getByRole('heading', { name: '从参考作品找灵感' })).toBeVisible();
  expect(await guide.locator('footer button').evaluateAll(buttons =>
    new Set(buttons.map(button => button.getBoundingClientRect().top)).size)).toBe(1);
  expect(await guide.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
  await guide.getByRole('button', { name: '打开找灵感' }).click();
  await expect(guide).toHaveCount(0);
  await expect(page.getByRole('region', { name: '找灵感' })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('button', { name: '找灵感', exact: true })).toBeVisible();
  await expect(guide).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('returning users see the workspace without a guide and can visit the official site from the account menu', async ({ page }) => {
  await app(page, { signedOut: true });
  await page.route('**/api/auth/login', (route) => route.fulfill({ json: auth }));
  await page.goto('/#/');
  await expect(page).toHaveURL(/#\/home$/);
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await expect(page).toHaveURL(/#\/login$/);
  await page.getByLabel('邮箱', { exact: true }).fill(user.email);
  await page.getByPlaceholder('请输入密码').fill('browser-test-password');
  await page.getByRole('button', { name: '登录并开始创作' }).click();
  await expect(page.getByRole('dialog', { name: '新手引导' })).toHaveCount(0);
  await page.getByRole('button', { name: new RegExp(user.name) }).click();
  await expect(page.getByRole('menuitem', { name: '个人中心' })).toBeVisible();
  const visitHomeItem = page.getByRole('menuitem', { name: '访问官网' });
  await expect(visitHomeItem).toBeVisible();
  await visitHomeItem.click();
  await expect(page).toHaveURL(/#\/home$/);
  await expect(page.getByRole('button', { name: '创作台', exact: true })).toBeVisible();
  await expect(page.getByText('还没有账号？立即注册')).toHaveCount(0);
  await page.getByRole('button', { name: '开始创作' }).first().click();
  await expect(page).toHaveURL(/#\/create$/);
  await page.getByRole('button', { name: new RegExp(user.name) }).click();
  await page.getByRole('menuitem', { name: '新手引导' }).click();
  await expect(page.getByRole('dialog', { name: '新手引导' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog', { name: '新手引导' })).toHaveCount(0);
});

test('inspiration unfolds inline above the title and composer and folds back on close', async ({ page }) => {
  await app(page);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.route('**/api/inspiration/**', (route) => route.fulfill({
    json: route.request().url().endsWith('/reports') ? [] : { videoAvailable: true, maxVideoBytes: 104857600, maxVideoSeconds: 120 },
  }));
  await page.goto('/#/create');
  const toggle = page.getByRole('button', { name: '找灵感', exact: true });
  const title = page.getByRole('heading', { name: '你好，想创作什么？' });
  const titleTop = (await title.boundingBox())!.y;
  await page.evaluate(() => window.scrollTo(0, 200));
  await toggle.click();
  const panel = page.getByRole('region', { name: '找灵感' });
  await expect(panel).toBeVisible();
  await expect(toggle).toHaveAttribute('aria-pressed', 'true');
  // Part of the page, not a modal: no dialog, the page scrolled to it, focus on its title.
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
  await expect(panel.getByRole('heading', { name: '找灵感' })).toBeFocused();
  const box = (await panel.boundingBox())!;
  expect(box.y + box.height).toBeLessThanOrEqual((await title.boundingBox())!.y);
  expect((await page.locator('.single-composer').boundingBox())!.y).toBeGreaterThan(box.y + box.height);
  // It has no scroll areas of its own: the wheel over it scrolls the page down to the composer.
  await page.mouse.move(box.x + box.width / 2, Math.min(box.y + box.height / 2, 600));
  await page.mouse.wheel(0, 900);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
  await expect(page.locator('.single-composer')).toBeInViewport();
  await page.keyboard.press('Escape');
  await expect(panel).toBeHidden();
  await expect(toggle).toHaveAttribute('aria-pressed', 'false');
  await expect(toggle).toBeFocused();
  // Back in its place on the page (the page itself may still be scrolled).
  await expect.poll(async () => Math.round((await title.boundingBox())!.y + await page.evaluate(() => window.scrollY))).toBe(Math.round(titleTop));
  // Reopening keeps what was typed.
  await toggle.click();
  await panel.getByLabel('本次创作的角色').fill('菲欧妮');
  await toggle.click();
  await expect(panel).toBeHidden();
  await toggle.click();
  await expect(panel.getByLabel('本次创作的角色')).toHaveValue('菲欧妮');
});

test('inspiration edits a brief and stages character and scene references for the director', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  const asset = { id: 'zhao-reference', name: '小照参考图', category: 'character' };
  const uploadedAsset = { id: 'wanzhou-reference', name: '挽昼参考.png', category: 'character', mediaType: 'image' };
  const sceneAsset = { id: 'scene-reference', name: '商场夜景', category: 'scene' };
  const library = [asset, sceneAsset];
  const sourceUrl = 'https://www.bilibili.com/video/BVexample/';
  const creativeDirection = '甜蜜互动，用互相逗趣表现好感';
  const directorDirection = '轻松调情，最后用反差收尾';
  const directorCharacters = '小照 × 挽昼';
  const directorNotes = '只用一个场景，保留双人伞道具。';
  const queued = { id: 'report-1', title: 'clip.webm', status: 'queued', referenceId: 'inspiration-upload', sourceUrl, creativeDirection };
  let finishImageUpload = () => {};
  const uploadResponse = new Promise<void>((resolve) => { finishImageUpload = resolve; });
  let submitted = false;
  let detailRequests = 0;
  let chatPosts = 0;
  let delayConversation = false;
  let finishConversationLoad = () => {};
  const conversationResponse = new Promise<void>((resolve) => { finishConversationLoad = resolve; });
  const existingConversation = '**/api/studio-agent/conversations/conversation-test?limit=50';
  await page.route(existingConversation, async (route) => {
    if (delayConversation) {
      delayConversation = false;
      await conversationResponse;
    }
    return route.fallback();
  });
  await page.route('**/api/agent/assets', async (route) => {
    const request = route.request();
    if (request.method() === 'POST') {
      expect(request.headers()['idempotency-key']).toBeTruthy();
      expect(request.postData()).toContain('name="category"\r\n\r\ncharacter');
      await uploadResponse;
      library.push(uploadedAsset);
      return route.fulfill({ json: uploadedAsset });
    }
    return route.fulfill({ json: library });
  });
  await page.route('**/api/agent/uploads', (route) => route.fulfill({ json: { id: queued.referenceId, name: 'clip.webm', mediaType: 'video' } }));
  await page.route('**/api/agent/uploads/*-reference', (route) => route.fulfill({ contentType: 'image/png', body: png }));
  await page.route('**/api/agent/uploads/inspiration-upload', (route) => route.fulfill({ contentType: 'video/webm', body: previewClip }));
  await page.route('**/api/inspiration/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname.endsWith('/config')) {
      return route.fulfill({ json: { searchAvailable: true, searchProvider: 'deepseek', analysisAvailable: true, analysisProvider: 'deepseek', linkAvailable: true, videoAvailable: true, maxVideoBytes: 104857600, maxVideoSeconds: 120 } });
    }
    if (url.pathname.endsWith('/search')) {
      expect(url.searchParams.get('q')).toBe('菲欧妮');
      return route.fulfill({ json: [{ url: sourceUrl, title: '菲欧妮小剧场' }] });
    }
    if (request.method() === 'POST') {
      expect(request.postDataJSON()).toMatchObject({ sourceUrl, referenceId: queued.referenceId, allowAnalysis: true, characters: '菲欧妮', analysisProvider: 'deepseek', creativeDirection });
      submitted = true;
      return route.fulfill({ status: 202, json: queued });
    }
    if (url.pathname.endsWith('/reports')) return route.fulfill({ json: submitted ? [{ ...queued, status: detailRequests > 0 ? 'completed' : 'running' }] : [] });
    detailRequests += 1;
    return route.fulfill({ json: {
      ...queued, status: detailRequests === 1 ? 'running' : 'completed', stage: detailRequests === 1 ? 'transcribing' : '', characters: '菲欧妮',
      report: { title: '留座实验', summary: '故事讲的是给朋友留座。', coverage: 'sampled_video', duration: 0.6, hasAudio: true, speechSource: 'asr', audienceBasis: 'content_only',
        timeline: [{ start: 0, end: 0.5, beat: '镜头切到两把椅子。' }],
        insights: [{ at: 0, observation: '藏起多余的椅子。', hypothesis: '嘴硬和动作形成反差。' }],
        ideas: [{ title: '双人伞', premise: '两人各自带了伞。', opening: '一把伞都没打开。', interaction: '都在等对方开口。', ending: '雨过天晴。', borrow: '动作先于表白。' }] },
    } });
  });
  await page.route('**/api/studio-agent/chat', (route) => {
    chatPosts += 1;
    return route.fulfill({
      contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' }, body: 'data: [DONE]\n\n',
    });
  });

  await page.goto('/#/create');
  await expect(page.getByText('message 259', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '历史对话', exact: true }).click();
  delayConversation = true;
  const oldLoad = page.waitForRequest(existingConversation);
  await page.getByRole('button', { name: /^Long chat/ }).click();
  const oldRequest = await oldLoad;
  await page.getByRole('button', { name: '找灵感', exact: true }).click();
  const panel = page.getByRole('region', { name: '找灵感' });
  const directionInput = panel.getByRole('textbox', { name: '创作方向（可选）' });
  await directionInput.fill(creativeDirection);
  await panel.getByRole('textbox', { name: '角色或关键词' }).fill('菲欧妮');
  await panel.getByRole('button', { name: '搜索 B 站' }).click();
  await expect(panel.getByText('DeepSeek 网页索引候选', { exact: false })).toBeVisible();
  await panel.getByRole('button', { name: '选为来源' }).click();
  await panel.getByRole('button', { name: '关注关键词' }).click();
  await expect(panel.getByRole('button', { name: '读取链接并拆解' })).toBeEnabled();
  await expect(panel.getByLabel('参考视频', { exact: true })).not.toBeVisible();
  await panel.getByRole('button', { name: '改用本地视频' }).click();
  const fileInput = panel.getByLabel('参考视频', { exact: true });
  await fileInput.dispatchEvent('cancel', { bubbles: true, cancelable: false });
  await expect(panel).toBeVisible();
  await expect(directionInput).toHaveValue(creativeDirection);
  await expect(panel.getByLabel('视频来源（可选）')).toHaveValue(sourceUrl);
  await fileInput.setInputFiles({ name: 'clip.webm', mimeType: 'video/webm', buffer: previewClip });
  await panel.getByRole('button', { name: '开始拆解' }).click();
  await expect(panel.getByText('正在识别对白', { exact: false })).toBeVisible();
  await expect(panel.getByText('镜头切到两把椅子。')).toBeVisible();
  await expect(panel.getByText('对白按音频片段对齐', { exact: false })).toBeVisible();
  await expect(panel.getByText('内容推断', { exact: false })).toBeVisible();
  await panel.getByRole('button', { name: '跳到 00:00' }).click();
  await expect(panel.locator('video')).toBeVisible();
  await panel.getByRole('button', { name: '创作点子' }).click();
  await expect(panel.getByRole('heading', { name: '回推剧本' })).toBeHidden();
  await panel.getByRole('button', { name: '内容拆解' }).click();
  await expect(panel.locator('video')).toBeVisible();
  await panel.getByRole('button', { name: '创作点子' }).click();
  await panel.getByRole('button', { name: '编辑制作简报' }).click();
  const brief = panel.getByRole('region', { name: '制作简报' });
  const directorDirectionInput = brief.getByRole('textbox', { name: '给导演的创作方向' });
  const charactersInput = brief.getByRole('textbox', { name: '出演角色' });
  await expect(directorDirectionInput).toHaveValue(creativeDirection);
  await expect(charactersInput).toHaveValue('菲欧妮');
  await directorDirectionInput.fill(directorDirection);
  await charactersInput.fill(directorCharacters);
  await brief.getByRole('textbox', { name: '补充要求（可选）' }).fill(directorNotes);
  await brief.getByText('从素材库选择', { exact: true }).click();
  await expect(brief.getByRole('heading', { name: '场景', exact: true })).toBeVisible();
  await brief.getByRole('checkbox', { name: sceneAsset.name }).check();
  await expect(brief.getByText('场景参考', { exact: true })).toBeVisible();
  await expect(brief.getByRole('textbox', { name: `「${sceneAsset.name}」对应角色` })).toHaveCount(0);
  await brief.getByRole('checkbox', { name: asset.name }).check();
  await brief.getByRole('textbox', { name: `「${asset.name}」对应角色` }).fill('小照');
  const imageInput = brief.locator('input[type="file"]');
  await imageInput.dispatchEvent('cancel', { bubbles: true, cancelable: false });
  await expect(brief).toBeVisible();
  await imageInput.setInputFiles({ name: 'wanzhou.png', mimeType: 'image/png', buffer: png });
  const handoff = brief.getByRole('button', { name: '交给 AI 导演' });
  await expect(handoff).toBeDisabled();
  await expect(directionInput).toHaveValue(creativeDirection);
  await panel.getByRole('button', { name: '关闭找灵感' }).click();
  await page.getByRole('button', { name: '找灵感', exact: true }).click();
  await expect(directorDirectionInput).toHaveValue(directorDirection);
  await expect(charactersInput).toHaveValue(directorCharacters);
  await expect(handoff).toBeDisabled();
  finishImageUpload();
  await brief.getByRole('textbox', { name: `「${uploadedAsset.name}」对应角色` }).fill('挽昼');
  await expect(brief.getByText('3 张', { exact: true })).toBeVisible();
  await handoff.click();
  await expect(panel).not.toBeVisible();
  await expect(page.getByText('已带入灵感简报')).toBeVisible();
  finishConversationLoad();
  await (await oldRequest.response())?.finished();
  await expect(page.getByText('message 259', { exact: true })).toHaveCount(0);
  const newId = await page.evaluate((userId) => localStorage.getItem('dreamina_studio_agent_conversation:' + userId), user.id);
  expect(newId).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
  expect(newId).not.toBe('conversation-test');
  expect(chatPosts).toBe(0);
  await page.getByRole('textbox', { name: '给 AI 导演发消息' }).fill('开头再快一些。');
  const chat = page.waitForRequest((request) => request.url().endsWith('/studio-agent/chat') && request.method() === 'POST');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const body = (await chat).postDataJSON();
  expect(body.id).toBe(newId);
  expect(body.executionMode).toBe('confirm');
  const message = body.messages.at(-1);
  expect(message.metadata.referenceIds).toEqual([sceneAsset.id, asset.id, uploadedAsset.id]);
  expect(message.parts[0].text).toContain('双人伞');
  expect(message.parts[0].text).toContain('藏起多余的椅子');
  expect(message.parts[0].text).toContain('开头再快一些。');
  expect(message.parts[0].text).toContain(directorNotes);
  expect(message.parts[0].text).toContain(`出演角色\n${directorCharacters}`);
  expect(message.parts[0].text).toContain(`小照：素材 ID ${asset.id}`);
  expect(message.parts[0].text).toContain(`挽昼：素材 ID ${uploadedAsset.id}`);
  expect(message.parts[0].text).toContain(`场景参考图\n- ${sceneAsset.name}：素材 ID ${sceneAsset.id}`);
  expect(message.parts[0].text).toContain(directorDirection);
  expect(message.parts[0].text).not.toContain(creativeDirection);
  await page.getByRole('button', { name: '历史对话', exact: true }).click();
  await page.getByRole('button', { name: /^Long chat/ }).click();
  await expect(page.getByText('message 259', { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.reload();
  await page.getByRole('button', { name: '找灵感', exact: true }).click();
  await expect(panel.getByRole('link', { name: '菲欧妮小剧场' })).toBeVisible();
  await expect(panel.getByRole('combobox', { name: '最近拆解' })).toBeHidden();
  await panel.getByRole('button', { name: '拆解报告', exact: true }).click();
  await expect(panel.getByRole('region', { name: '参考素材' })).toBeHidden();
  await panel.getByRole('combobox', { name: '最近拆解' }).selectOption(queued.id);
  await panel.getByRole('button', { name: '创作点子' }).click();
  await panel.getByRole('button', { name: '编辑制作简报' }).click();
  await expect(directorDirectionInput).toHaveValue(creativeDirection);
  await expect(charactersInput).toHaveValue('菲欧妮');
  expect((await panel.boundingBox())?.width).toBeLessThan(390);
  expect(errors).toEqual([]);
});

test('general inspiration keeps neutral keywords, shows quota and recovers a failed report', async ({ page }) => {
  await app(page);
  let first = true;
  let available = true;
  const report = { id: 'general-video', theme: 'general', status: 'completed', title: '清晨咖啡' };
  await page.route('**/api/inspiration/**', route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname.endsWith('/config')) return route.fulfill({ json: {
      themes: ['general', 'zzz'], searchAvailable: true, videoAvailable: false, linkAvailable: true,
      analysisProvider: 'deepseek', analysisAvailable: true, quota: { limit: 8, remaining: available ? 1 : 0 },
    } });
    if (url.pathname.endsWith('/search')) {
      expect(url.searchParams.get('theme')).toBe('general');
      return route.fulfill({ json: [{ url: 'https://www.bilibili.com/video/BVsample/', title: '咖啡店' }] });
    }
    if (request.method() === 'POST') {
      expect(request.postDataJSON()).toMatchObject({ theme: 'general', characters: '' });
      available = false;
      return route.fulfill({ status: 202, json: report });
    }
    if (url.pathname.endsWith('/reports')) return route.fulfill({ json: [report] });
    if (first) {
      first = false;
      return route.fulfill({ status: 503, json: { detail: '临时故障' } });
    }
    return route.fulfill({ json: { ...report, report: {
      title: '实际报告', coverage: 'link_page', summary: '清晨的水面', timeline: [], insights: [], ideas: [],
    } } });
  });
  await page.goto('/#/create');
  await page.getByRole('button', { name: '找灵感', exact: true }).click();
  const panel = page.locator('.inspiration-inline');
  await expect(panel.getByRole('button', { name: '通用短片' })).toHaveAttribute('aria-pressed', 'true');
  await panel.getByRole('button', { name: '绝区零小剧场' }).click();
  await panel.getByRole('button', { name: '通用短片' }).click();
  await panel.getByLabel('角色或关键词').fill('咖啡');
  await panel.getByRole('button', { name: '搜索 B 站' }).click();
  await panel.getByRole('button', { name: '选为来源' }).click();
  await expect(panel.getByLabel('本次创作的角色')).toHaveValue('');
  const submit = panel.getByRole('button', { name: '读取链接并拆解' });
  await submit.click();
  await expect(panel).toContainText('剩余 0 / 8 次拆解');
  await expect(submit).toBeDisabled();
  await expect(panel.getByLabel('最近拆解')).toBeVisible();
  await panel.getByRole('button', { name: '重新加载报告' }).click();
  await expect(panel.getByText('清晨的水面')).toBeVisible();
});

test('inspiration submits multiline Douyin share text and displays the extracted source', async ({ page }) => {
  await app(page);
  await page.setViewportSize({ width: 390, height: 844 });
  const sourceUrl = 'https://v.douyin.com/ShareAb12/';
  const shareText = `3.21 复制打开抖音，看看这条作品\n【${sourceUrl}?share=example】\n复制此链接打开抖音`;
  const report = { id: 'douyin-share', title: '抖音链接拆解', status: 'queued', sourceUrl };
  await page.route('**/api/inspiration/**', (route) => {
    const request = route.request();
    if (request.url().endsWith('/config')) return route.fulfill({ json: {
      analysisAvailable: true, analysisProvider: 'deepseek', linkAvailable: true,
    } });
    if (request.method() === 'POST') {
      expect(request.postDataJSON()).toMatchObject({ sourceUrl: shareText, referenceId: '', allowAnalysis: true });
      return route.fulfill({ status: 202, json: report });
    }
    if (request.url().endsWith('/reports')) return route.fulfill({ json: [] });
    return route.fulfill({ json: { ...report, status: 'completed', report: {
      title: '抖音链接拆解', coverage: 'link_page', summary: '已读取作品简介。', timeline: [], insights: [], ideas: [],
    } } });
  });

  await page.goto('/#/create');
  await page.getByRole('button', { name: '找灵感', exact: true }).click();
  const panel = page.getByRole('region', { name: '找灵感' });
  const source = panel.getByLabel('视频来源（可选）');
  await source.fill(shareText);
  await panel.getByRole('button', { name: '读取链接并拆解' }).click();
  await expect(panel.getByRole('link', { name: '打开来源' })).toHaveAttribute('href', sourceUrl);
  await panel.getByRole('button', { name: '参考素材', exact: true }).click();
  await expect(source).toHaveValue(sourceUrl);
});

for (const downloaded of [true, false]) {
  test(`inspiration analyzes a pasted video link without uploading (${downloaded ? 'downloaded video' : 'page fallback'})`, async ({ page }) => {
    const { uploads } = await app(page);
    if (downloaded) await page.setViewportSize({ width: 390, height: 844 });
    const sourceUrl = 'https://www.bilibili.com/video/BVlinkonly/';
    const queued = { id: 'link-report', title: '链接拆解', status: 'queued', referenceId: '', sourceUrl };
    let submitted = false;
    let detailRequests = 0;
    await page.route('**/api/inspiration/**', (route) => {
      const request = route.request();
      if (request.url().endsWith('/config')) return route.fulfill({ json: {
        searchAvailable: false, analysisAvailable: true, analysisProvider: 'deepseek', linkAvailable: true, videoAvailable: true,
        bilibiliDownloadAvailable: true, maxVideoSeconds: 120,
      } });
      if (request.method() === 'POST') {
        expect(request.postDataJSON()).toMatchObject({ sourceUrl, referenceId: '', transcript: '', analysisProvider: 'deepseek' });
        submitted = true;
        return route.fulfill({ status: 202, json: queued });
      }
      if (request.url().endsWith('/reports')) {
        return route.fulfill({ json: submitted ? [{ ...queued, status: detailRequests > 0 ? 'completed' : 'running' }] : [] });
      }
      if (detailRequests++ === 0) return route.fulfill({ json: { ...queued, status: 'running', stage: 'downloading' } });
      return route.fulfill({ json: { ...queued, status: 'completed', report: {
        title: '链接里的新创意', sourceDownloaded: downloaded, coverage: downloaded ? 'sampled_video' : 'link_page',
        summary: '角色互相给对方留座。', duration: 48, hasAudio: downloaded,
        timeline: downloaded ? [{ start: 0, end: 4, beat: '镜头切到两把椅子。' }] : [],
        warnings: downloaded ? [] : ['B 站暂时限制了视频读取，可以稍后重试。'], audienceBasis: 'content_only', insights: [], ideas: [],
      } } });
    });
    await page.goto('/#/create');
    await page.getByRole('button', { name: '找灵感', exact: true }).click();
    const panel = page.getByRole('region', { name: '找灵感' });
    await panel.getByLabel('视频来源（可选）').fill(sourceUrl);
    await expect(panel.getByText('系统会自动下载 B 站的画面和音轨', { exact: false })).toBeVisible();
    await panel.getByRole('button', { name: '读取链接并拆解' }).click();
    if (downloaded) await expect(panel.getByRole('button', { name: '拆解报告', exact: true })).toHaveAttribute('aria-pressed', 'true');
    await expect(panel.getByText('正在下载参考视频', { exact: false })).toBeVisible();
    if (downloaded) {
      await expect(panel.getByText('已下载原片 · DeepSeek 关键帧拆解 · 00:48')).toBeVisible();
      await expect(panel.getByRole('heading', { name: '回推剧本' })).toBeVisible();
    } else {
      await expect(panel.getByText('链接网页资料', { exact: true })).toBeVisible();
      await expect(panel.getByText('B 站暂时限制了视频读取，可以稍后重试。')).toBeVisible();
      await expect(panel.getByRole('heading', { name: '回推剧本' })).not.toBeVisible();
    }
    expect(uploads).toEqual([]);
  });
}

test('the result shows one queue note with useful numbers and hides it while generating', async ({ page }) => {
  await app(page);
  const studioQueue = { source: 'studio', phase: 'video_generation', status: 'queued', position: 3, estimatedWaitSeconds: 120 };
  const officialQueue = { source: 'jimeng_cli', phase: 'jimeng_official', status: 'queued', position: 4, estimatedWaitSeconds: 180 };
  let latest = {
    id: 'queue-preview', idea: '窗边的暖光', creationMode: 'single', taskType: 'text2video', mediaType: 'video',
    duration: 5, progress: 24, status: 'queued', stage: 'jimeng_queued', createdAt: 1, updatedAt: 1, scenes: [],
    queue: studioQueue, officialQueue: null as typeof officialQueue | null,
    upstreamOfficialQueue: { ...officialQueue, source: 'jimeng_cli_upstream', phase: 'jimeng_official_upstream', position: 99 },
  };
  await page.route('**/api/agent/events', (route) => route.fulfill({ status: 503 }));
  await page.route('**/api/agent/runs', (route) => (
    route.request().method() === 'POST' ? route.fulfill({ json: latest }) : route.fallback()
  ));
  await page.route('**/api/agent/runs/queue-preview*', (route) => route.fulfill({ json: latest }));

  await page.goto('/#/create');
  await page.getByRole('textbox', { name: '文生视频提示词' }).fill(latest.idea);
  await page.getByRole('button', { name: '生成', exact: true }).click();

  const facts = page.getByRole('complementary', { name: '任务信息' });
  const note = facts.locator('.single-stage-copy');
  await expect(note).toHaveText('站内排队 · 第 3 位 · 预计 2 分钟');
  await expect(facts.getByRole('button', { name: '取消生成' })).toBeVisible();
  await expect(facts.getByText('第 99 位', { exact: false })).toHaveCount(0);

  latest = { ...latest, status: 'generating', stage: 'jimeng_waiting_external', updatedAt: 2,
    queue: { ...studioQueue, status: 'processing' }, officialQueue };
  await expect(note).toHaveText('即梦排队 · 第 4 位 · 预计 3 分钟');

  latest = { ...latest, stage: 'jimeng_generating', updatedAt: 3,
    officialQueue: { ...officialQueue, status: 'processing' } };
  await expect(note).toHaveCount(0);
  await expect(facts.locator('.single-result-progress')).toBeVisible();
  await expect(facts.getByText('分辨率')).toBeVisible();
});

async function installLiveRunStream(page: Page) {
  // Keep the browser stream open. A new connection would trigger its own refresh.
  await page.addInitScript(() => {
    const original = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const url = input instanceof Request ? input.url : String(input);
      if (!url.endsWith('/api/agent/events')) return original(input, init);
      const body = new ReadableStream({
        start(controller) {
          const send = (event: Event) => controller.enqueue(new TextEncoder().encode((event as CustomEvent).detail));
          window.addEventListener('qa-run-events', send, { signal: init?.signal ?? undefined });
        },
      });
      return Promise.resolve(new Response(body, { headers: { 'Content-Type': 'text/event-stream' } }));
    };
  });
}

for (const delivery of ['late progress', 'completion and late progress together', 'completion and tied queue status'] as const) {
  test('active task survives ' + delivery, async ({ page }) => {
    const state = await app(page);
    const queued = {
      id: 'race-video', idea: '雨停后的荷塘', creationMode: 'single', taskType: 'text2video',
      mediaType: 'video', duration: 5, status: 'queued', stage: 'jimeng_queued', progress: 0,
      createdAt: 1, updatedAt: 1, scenes: [],
    };
    const active = { ...queued, status: 'generating', stage: 'jimeng_generating', progress: 55, updatedAt: 4 };
    const finished = { ...active, status: 'completed', stage: 'completed', progress: 100, updatedAt: 6,
      finalVideoUrl: '/race-result.webm' };
    await page.clock.install();
    await installLiveRunStream(page);
    let polls = 0;
    let submitted = 0;
    await page.route('**/api/agent/runs', (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      submitted++;
      return route.fulfill({ json: queued });
    });
    await page.route('**/api/agent/runs/race-video*', (route) => {
      polls++;
      if (polls === 1) return route.fulfill({ json: active });
      if (delivery === 'late progress') return route.fulfill({ json: finished });
      return route.fulfill({ status: 503, json: { detail: 'offline' } });
    });
    await page.route('**/race-result.webm', (route) => route.fulfill({ contentType: 'video/webm', body: previewClip }));
    await page.goto('/#/create');
    const prompt = page.getByRole('textbox', { name: '文生视频提示词' });
    await prompt.fill(queued.idea);
    await page.getByRole('button', { name: '生成', exact: true }).click();
    const card = page.locator('.single-result-panel');
    await expect.poll(() => polls).toBe(1);
    await expect(card.locator('.single-result-progress')).toBeVisible();
    await expect(card.getByRole('button', { name: '取消生成' })).toHaveCount(0);
    // Two events can be decoded together before React commits either update.
    const batch = delivery === 'late progress'
      ? [{ ...active, progress: 40, updatedAt: 3 }]
      : [finished, delivery === 'completion and tied queue status'
        ? { ...queued, updatedAt: 6 }
        : { ...active, progress: 60, updatedAt: 5 }];
    await page.evaluate((items) => {
      const detail = items.map((item) => 'event: agent_run\ndata: ' + JSON.stringify(item) + '\n\n').join('');
      window.dispatchEvent(new CustomEvent('qa-run-events', { detail }));
    }, batch);
    if (delivery === 'late progress') await page.clock.fastForward(16_000);
    await expect(card.locator('video')).toHaveAttribute('src', /race-result\.webm/, { timeout: 5000 });
    await expect(card.locator('.single-result-progress')).toHaveCount(0);
    expect(submitted).toBe(1);
    expect(polls).toBe(delivery === 'late progress' ? 2 : 1);
    expect(state.errors).toEqual([]);
  });
}

test('live progress keeps the active retry stoppable and reflects a remote stop', async ({ page }) => {
  const state = await app(page);
  await installLiveRunStream(page);
  const source = {
    id: 'live-source', idea: '雪后的竹林', creationMode: 'single', taskType: 'text2video', mediaType: 'video',
    status: 'failed', stage: 'failed', duration: 5, progress: 15, createdAt: 1, updatedAt: 1, scenes: [],
  };
  const active = {
    ...source, id: 'live-retry', autoRetryRootId: source.id,
    status: 'generating', stage: 'jimeng_generating', progress: 30, updatedAt: 3,
  };
  let stopped = false;
  let polls = 0;
  await page.route('**/api/agent/runs', route => (
    route.request().method() === 'POST' ? route.fulfill({ json: source }) : route.fallback()
  ));
  await page.route(/\/api\/agent\/runs\/live-(source|retry)\?follow_retry=true/, route => {
    polls++;
    return route.fulfill({ json: {
      ...active, ...(stopped ? { progress: 80, updatedAt: 8 } : {}),
      autoRetry: { enabled: !stopped, stopped, canStart: false, attempts: 1 },
    } });
  });
  await page.goto('/#/create');
  await page.getByRole('textbox', { name: '文生视频提示词' }).fill(source.idea);
  await page.getByRole('button', { name: '生成', exact: true }).click();
  const card = page.locator('.single-result-panel');
  const stop = card.getByRole('button', { name: '取消自动提交' });
  await expect(stop).toBeVisible();
  const event = () => page.evaluate(run => {
    const detail = 'event: agent_run\ndata: ' + JSON.stringify(run) + '\n\n';
    window.dispatchEvent(new CustomEvent('qa-run-events', { detail }));
  }, { ...active, progress: 80, updatedAt: 8 });
  await event();
  await expect(card.locator('.single-result-progress')).toContainText('80%');
  await expect(stop).toBeVisible();
  expect(polls).toBe(1);
  // The backend publishes the same run timestamp when only the switch changes.
  stopped = true;
  await event();
  await expect(card.getByText('已取消自动提交')).toBeVisible();
  await expect(stop).toHaveCount(0);
  expect(polls).toBe(2);
  expect(state.errors).toEqual([]);
});

test('workspace follows the latest video retry and lets the user stop it', async ({ page }) => {
  await app(page);
  const failed = {
    id: 'retry-source', creditCost: 70, estimatedCreditCost: 150, idea: '保存在原任务中的提示词', creationMode: 'single', taskType: 'text2video',
    mediaType: 'video', jimengModel: 'seedance2.0fast', resolution: '720p', ratio: '16:9', duration: 5,
    status: 'failed', stage: 'failed', progress: 20, createdAt: 1, updatedAt: 1,
    scenes: [{ status: 'failed', error: '测试生成失败' }], finalVideoUrl: null as string | null,
    autoRetry: { enabled: false, canStart: true, attempts: 0, revision: 0 as number | undefined },
  };
  let latest = failed;
  const toggles: { enabled: boolean; expectedRevision?: number }[] = [];
  let conflictRead = false;
  await page.route('**/api/agent/runs', (route) => (
    route.request().method() === 'POST' ? route.fulfill({ json: failed }) : route.fallback()
  ));
  await page.route(/\/api\/agent\/runs\/retry-(source|first|second)([/?]|$)/, async (route) => {
    if (route.request().method() === 'PATCH') {
      const body = route.request().postDataJSON();
      toggles.push(body);
      if (toggles.length === 3) {
        latest = { ...latest, creditCost: 0, autoRetry: { ...latest.autoRetry, revision: 8 } };
        return route.fulfill({ status: 409, json: { detail: '其他窗口刚刚停止了自动重试，请重新确认' } });
      }
      latest = { ...latest, autoRetry: { ...latest.autoRetry, enabled: body.enabled } };
    } else if (toggles.length === 3) {
      conflictRead = true;
    }
    await route.fulfill({ json: latest });
  });
  await page.route('**/retry-result.webm', (route) => route.fulfill({ contentType: 'video/webm', body: previewClip }));

  await page.goto('/#/create');
  const prompt = page.getByRole('textbox', { name: '文生视频提示词' });
  await prompt.fill(failed.idea);
  await page.getByRole('button', { name: '生成', exact: true }).click();
  const card = page.locator('.single-result-panel');
  const start = card.getByRole('button', { name: '自动重试', exact: true });
  const stop = card.getByRole('button', { name: '取消自动提交' });
  await expect(start).toBeVisible();
  await expect(start).toHaveAccessibleDescription(/每次最多扣 70 积分/);
  const viewport = page.viewportSize();
  await page.setViewportSize({ width: 375, height: 740 });
  const price = card.getByText(/每次最多扣 70 积分/);
  await price.scrollIntoViewIfNeeded();
  await expect(price).toBeInViewport({ ratio: 0.95 });
  await expect(start).toBeInViewport({ ratio: 0.95 });
  if (viewport) await page.setViewportSize(viewport);
  await prompt.fill('这是编辑器里的新草稿');
  await start.click();
  await expect(stop).toBeVisible();
  await expect(card.getByText('等待重新提交')).toBeVisible();
  latest = {
    ...latest, id: 'retry-first', status: 'queued', stage: 'queued', scenes: [], updatedAt: 2,
    autoRetry: { enabled: true, canStart: false, attempts: 1, revision: undefined },
  };
  await expect(card.getByText('已重试 1 次')).toBeVisible({ timeout: 20000 });
  await stop.click();
  await expect(stop).toHaveCount(0);
  await expect(card.getByRole('button', { name: '取消生成' })).toBeVisible();

  latest = { ...failed, id: latest.id, creditCost: 10, updatedAt: 3, autoRetry: { ...failed.autoRetry, attempts: 1, revision: 7 } };
  await expect(start).toBeVisible({ timeout: 20000 });
  await expect(start).toHaveAccessibleDescription(/每次最多扣 10 积分/);
  await start.click();
  await expect(page.getByText(/其他窗口刚刚停止了自动重试/).first()).toBeVisible();
  await expect.poll(() => conflictRead).toBe(true);
  await expect(start).toBeEnabled();
  await expect(start).toHaveAccessibleDescription(/需要积分时会暂停/);
  await expect(prompt).toHaveValue('这是编辑器里的新草稿');
  expect(toggles).toEqual([{ enabled: true, expectedRevision: 0 }, { enabled: false }, { enabled: true, expectedRevision: 7 }]);
  await start.click();
  await expect(stop).toBeVisible();
  latest = {
    ...latest, id: 'retry-second', status: 'completed', stage: 'completed', progress: 100,
    scenes: [], updatedAt: 4, finalVideoUrl: '/retry-result.webm',
    autoRetry: { enabled: false, canStart: false, attempts: 2, revision: undefined },
  };
  await expect(card.locator('video')).toHaveAttribute('src', /retry-result\.webm/, { timeout: 20000 });
  await expect(stop).toHaveCount(0);
  await expect(card.getByText('已重试 2 次')).toBeVisible();
  await expect(prompt).toHaveValue('这是编辑器里的新草稿');
  expect(toggles).toHaveLength(4);
  expect(toggles[3]).toEqual({ enabled: true, expectedRevision: 8 });
});

test('refresh and route changes restore prompt parameters and unsubmitted binary files',async({page})=>{
  const state=await app(page);
  await page.goto('/#/create');
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toBeEnabled();
  await page.getByRole('radio',{name:'图片',exact:true}).click();
  await page.getByRole('tab',{name:'图生图',exact:true}).click();
  await page.getByRole('textbox',{name:'图生图提示词'}).fill('刷新后保留的中文创意');
  await page.locator('.single-composer input[type=file]').first().setInputFiles({name:'reference.png',mimeType:'image/png',buffer:png});
  await expect(page.locator('.single-reference-item')).toHaveCount(1);
  await expect.poll(()=>page.evaluate(()=>JSON.parse(localStorage.getItem('dreamina-draft-v1:browser-user')||'null')?.draft.references.length)).toBe(1);
  await page.waitForTimeout(500);
  await page.reload();
  await expect(page.getByRole('textbox',{name:'图生图提示词'})).toHaveValue('刷新后保留的中文创意');
  await expect(page.locator('.single-reference-item')).toHaveCount(1);
  await page.getByRole('button',{name:'生成',exact:true}).click();
  await expect(page.getByRole('button',{name:'取消生成',exact:true})).toBeVisible();
  expect(state.uploads).toHaveLength(1);
  await page.evaluate(()=>{location.hash='#/profile';});
  await expect(page.locator('.single-composer')).toHaveCount(0);
  await page.evaluate(()=>{location.hash='#/create';});
  await expect(page.getByRole('textbox',{name:'图生图提示词'})).toHaveValue('刷新后保留的中文创意');
  await page.route('**/api/agent/uploads/uploaded-1',route=>route.fulfill({status:404,body:''}));
  await page.getByRole('button',{name:'生成',exact:true}).click();
  await expect.poll(()=>state.uploads.length).toBe(2);
  expect(state.uploads[0]).toBe(state.uploads[1]);
  await expect(page.getByRole('button',{name:'生成',exact:true})).toBeEnabled();
  await page.getByRole('button',{name:'清空',exact:true}).click();
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toHaveValue('');
  await page.waitForTimeout(500); await page.reload();
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toHaveValue('');
  await expect(page.locator('.single-reference-item')).toHaveCount(0);
  expect(state.errors).toEqual([]);
});

test('the workspace prompt grows with text and remains resizable by dragging', async ({ page }) => {
  await app(page);
  await page.goto('/#/create');
  await page.getByRole('tab', { name: '全能参考', exact: true }).click();
  const prompt = page.getByRole('textbox', { name: '全能参考提示词' });
  const height = () => prompt.evaluate((node) => node.clientHeight);
  const overflow = () => prompt.evaluate((node) => node.scrollHeight - node.clientHeight);
  const toolbar = page.locator('.single-composer-toolbar');
  const initialHeight = await height();
  const initialToolbarTop = (await toolbar.boundingBox())!.y;
  const multilinePrompt = '镜头从街道缓慢推近。\n'.repeat(14);

  await prompt.fill(multilinePrompt);
  const expandedHeight = await height();
  expect(expandedHeight).toBeGreaterThan(initialHeight + 100);
  expect(await overflow()).toBeLessThanOrEqual(1);
  expect((await toolbar.boundingBox())!.y).toBeGreaterThan(initialToolbarTop + 100);

  await prompt.fill('');
  expect(await height()).toBe(initialHeight);
  expect(await prompt.evaluate((node) => getComputedStyle(node).resize)).toBe('none');
  const handle = page.getByRole('separator', { name: '调整提示词输入框高度', exact: true });
  const card = (await page.locator('.single-composer').boundingBox())!;
  const grip = (await handle.boundingBox())!;
  expect(Math.abs(grip.x + grip.width / 2 - (card.x + card.width / 2))).toBeLessThanOrEqual(1);
  expect(Math.abs(grip.y + grip.height / 2 - (card.y + card.height))).toBeLessThanOrEqual(1);
  await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
  await page.mouse.down();
  await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2 + 80, { steps: 8 });
  await page.mouse.up();
  const draggedHeight = await height();
  expect(draggedHeight).toBeGreaterThan(initialHeight + 60);

  await prompt.fill(multilinePrompt);
  expect(await height()).toBe(expandedHeight);
  await prompt.fill(multilinePrompt.repeat(10));
  expect(await overflow()).toBeGreaterThan(0);
  await prompt.fill('');
  expect(await height()).toBe(draggedHeight);

  await prompt.fill('镜头从街道缓慢推近。'.repeat(24));
  const desktopHeight = await height();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(height).toBeGreaterThan(desktopHeight);
  expect(await overflow()).toBeLessThanOrEqual(1);
});

test('a long workspace prompt stops at the height cap and can be dragged back up', async ({ page }) => {
  await app(page);
  await page.goto('/#/create');
  await page.getByRole('tab', { name: '文生视频', exact: true }).click();
  const prompt = page.getByRole('textbox', { name: '文生视频提示词' });
  const height = () => prompt.evaluate((node) => node.clientHeight);
  const overflow = () => prompt.evaluate((node) => node.scrollHeight - node.clientHeight);
  const handle = page.getByRole('separator', { name: '调整提示词输入框高度', exact: true });
  const drag = async (dy: number) => {
    const box = (await handle.boundingBox())!;
    const x = box.x + box.width / 2;
    const y = box.y + box.height / 2;
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x, y + dy, { steps: 10 });
    await page.mouse.up();
  };
  const longPrompt = '镜头从街道缓慢推近。\n'.repeat(40);

  await prompt.fill(longPrompt);
  const cappedHeight = await height();
  expect(cappedHeight).toBeGreaterThan(380);
  expect(cappedHeight).toBeLessThanOrEqual(392);
  expect(await overflow()).toBeGreaterThan(0);

  await drag(-180);
  const shrunkHeight = await height();
  expect(shrunkHeight).toBeLessThan(cappedHeight - 150);
  await prompt.fill(`${longPrompt}继续补充镜头细节。\n`.repeat(2));
  expect(await height()).toBe(shrunkHeight);

  await drag(400);
  expect(await height()).toBe(cappedHeight);

  await handle.focus();
  await page.keyboard.press('ArrowUp');
  expect(await height()).toBe(cappedHeight - 24);
  await handle.dblclick();
  expect(await height()).toBe(cappedHeight);
  await prompt.fill('');
  expect(await height()).toBeLessThan(160);
});

test('transient authentication failure preserves session and user draft',async({page})=>{
  const state=await app(page,{authFailure:true});
  await page.goto('/#/create');
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toBeEnabled();
  await page.getByRole('textbox',{name:'文生视频提示词'}).fill('弱网草稿');
  await expect(page.getByText('连接暂时中断，已保留登录状态和草稿。恢复网络后重试。',{exact:false})).toBeVisible();
  await page.waitForTimeout(500); await page.reload();
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toHaveValue('弱网草稿');
  expect(await page.evaluate(()=>!!localStorage.getItem('dreamina_studio_session_auth'))).toBe(true);
  expect(state.errors).toEqual([]);
});

test('notification retry and task links work in the studio and across routes without replacing a draft', async ({ page }) => {
  const { errors } = await app(page);
  const task = { id: 'notice-run', creationMode: 'single', idea: '通知中的视频', taskType: 'text2video',
    mediaType: 'video', status: 'completed', stage: 'completed', createdAt: 10, updatedAt: 15, scenes: [],
    finalVideoUrl: '/notice-preview.webm' };
  const notice = { id: 'notice', type: 'task_completed', title: '视频生成完成', entityId: task.id,
    createdAt: 15, actionPath: '#/create', readAt: null };
  let available = false;
  let read = false;
  await page.route('**/api/notifications?*', route => available
    ? route.fulfill({ json: [{ ...notice, readAt: read ? 20 : null }] })
    : route.fulfill({ status: 503, json: { detail: '通知暂时不可用' } }));
  await page.route('**/api/notifications/notice/read', route => {
    read = true;
    return route.fulfill({ json: { ...notice, readAt: 20 } });
  });
  await page.route('**/api/agent/runs/notice-run', route => route.fulfill({ json: task }));
  await page.route('**/notice-preview.webm', route => route.fulfill({ contentType: 'video/webm', body: previewClip }));
  await page.goto('/#/create');
  const prompt = page.getByRole('textbox', { name: '首尾帧提示词' });
  await page.getByRole('tab', { name: '首尾帧' }).click();
  await prompt.fill('还没提交的两帧');
  await page.locator('.single-clip-stage input[type=file]').first().setInputFiles(
    ['first.png', 'last.png'].map(name => ({ name, mimeType: 'image/png', buffer: png })));
  await expect(page.locator('.single-reference-item')).toHaveCount(2);
  await page.locator('.notification-bell').click();
  const reload = page.getByRole('button', { name: '重新加载' });
  await expect(reload).toBeVisible();
  await expect(page.getByText('暂无通知')).toHaveCount(0);
  available = true;
  await reload.click();
  for (const path of ['create', 'credits']) {
    if (path === 'credits') {
      await page.getByRole('button', { name: /^积分中心，/ }).click();
      await page.locator('.credits-shell .notification-bell').click();
    }
    await page.locator('.notification-item').filter({ hasText: '视频生成完成' }).click();
    await expect(page.locator('.single-result-panel')).toContainText('通知中的视频');
    await expect(prompt).toHaveValue('还没提交的两帧');
    await expect(page.locator('.single-reference-item')).toHaveCount(2);
    await expect(page.locator('.notification-bell')).toHaveAccessibleName('通知');
  }
  expect(read).toBe(true);
  expect(errors).toEqual([]);
});

test('web director starters and conversation search preserve the unsent draft', async ({ page }) => {
  const { requests, errors } = await app(page);
  await page.addInitScript(() => localStorage.setItem('dreamina_studio_agent_open', '1'));
  await page.goto('/#/create');
  const panel = page.locator('aside.studio-agent-panel');
  await expect(panel.getByRole('heading', { name: '今天想拍什么？' })).toBeVisible();
  await expect(panel.locator('.director-welcome img')).toHaveCount(0);
  await panel.getByRole('button', { name: '换一组' }).click();
  await panel.getByRole('button', { name: '设计电影运镜' }).click();
  const draft = panel.getByLabel('给 AI 导演发消息');
  await expect(draft).toBeFocused();
  await expect(draft).toHaveValue(/霓虹雨夜/);
  await panel.getByRole('button', { name: '历史对话' }).click();
  const search = panel.getByRole('searchbox', { name: '搜索对话标题' });
  await search.fill('不存在');
  await expect(panel.getByText('没有匹配的对话')).toBeVisible();
  await search.fill(' long ');
  await expect(panel.getByText('Long chat')).toBeVisible();
  await panel.getByRole('button', { name: '返回对话' }).click();
  await expect(draft).toHaveValue(/霓虹雨夜/);
  expect(requests).not.toContain('/studio-agent/chat');
  expect(errors).toEqual([]);
});

test('a phone can use an asset from a text draft, clear a category filter and keep the prompt', async ({ browser, baseURL }) => {
  const context = await browser.newContext({
    baseURL, viewport: { width: 320, height: 660 }, hasTouch: true, isMobile: true, reducedMotion: 'reduce',
  });
  try {
    const page = await context.newPage();
    const { errors } = await app(page);
    await page.route('**/api/agent/assets', route => route.fulfill({ json: [
      { id: 'rain', name: '小雨', category: 'character', thumbUrl: '/rain.png' },
      { id: 'river', name: '江南漫步与水乡早晨.png', category: 'scene', thumbUrl: '/river.png' },
    ] }));
    await page.route(/\/(rain|river)\.png$/, route => route.fulfill({ body: png, contentType: 'image/png' }));
    await page.goto('/#/create');
    await page.getByRole('textbox', { name: '文生视频提示词' }).fill('清晨江面');
    await page.getByRole('button', { name: '打开资产库' }).click();
    const panel = page.getByRole('complementary', { name: '资产库' });
    await panel.getByRole('searchbox').fill('找不到的角色');
    await expect(panel.getByRole('button', { name: '清除搜索' })).toBeVisible();
    await panel.getByRole('tab', { name: /场景/ }).click();
    await expect(panel.getByRole('searchbox')).toHaveValue('');
    const use = panel.getByRole('button', { name: /用作创作台参考图/ });
    await expect(use).toBeDisabled();
    await panel.getByRole('button', { name: /切换到图生视频/ }).click();
    await expect(use).toBeEnabled();
    await expect(use).toBeInViewport();
    await use.click();
    await expect(page.getByRole('tab', { name: '图生视频' })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByRole('textbox', { name: '图生视频提示词' })).toHaveValue('清晨江面');
    await expect(page.getByRole('button', { name: /移除江南/ })).toBeVisible();
    expect(errors).toEqual([]);
  } finally {
    await context.close();
  }
});

test('web asset sidebar switches thumbnail size without losing the category or filter', async ({ page }) => {
  const { errors } = await app(page);
  await page.route('**/api/agent/assets', (route) => route.fulfill({ json: ['小雨', '小林'].map((name, i) => ({
    id: 'actor-' + i, name, size: 1024, mediaType: 'image', category: 'character', createdAt: 1,
  })) }));
  await page.route('**/api/agent/uploads/actor-*', (route) => route.fulfill({ body: png, contentType: 'image/png' }));
  await page.goto('/#/create');
  await page.getByRole('button', { name: '打开资产库', exact: true }).click();
  const panel = page.locator('aside.asset-library-panel');
  await expect(panel.getByRole('progressbar', { name: '资产库图片容量' })).toHaveJSProperty('value', 2);
  await panel.getByRole('searchbox').fill('小雨');
  const tile = panel.getByRole('button', { name: '查看 小雨 全图' });
  const initial = await tile.boundingBox();
  const large = panel.getByRole('button', { name: '大图模式' });
  await large.click();
  await expect(large).toHaveAttribute('aria-pressed', 'true');
  expect((await tile.boundingBox())!.width).toBeGreaterThan(initial!.width);
  await expect(panel.locator('.asset-tile')).toHaveCount(1);
  await large.click();
  expect((await tile.boundingBox())!.width).toBe(initial!.width);
  expect(errors).toEqual([]);
});

test('long chat renders bounded pages and retains access to earliest messages',async({page})=>{
  const state=await app(page,{chat:true});
  await page.goto('/#/create');
  await expect(page.locator('.agent-message-list .agent-message')).toHaveCount(50);
  await expect(page.getByText('message 259',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'查看更早消息',exact:true}).click();
  await expect(page.getByText('message 160',{exact:true})).toBeVisible();
  await expect(page.locator('.agent-message-list .agent-message')).toHaveCount(50);
  for(let i=0;i<4;i++) {await page.getByRole('button',{name:'查看更早消息',exact:true}).click();await page.waitForTimeout(150);}
  await expect(page.getByText('message 0',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'返回最新消息',exact:true}).click();
  await expect(page.getByText('message 259',{exact:true})).toBeVisible();
  await page.screenshot({path:'test-results/phase3-chat-desktop.png',fullPage:true});
  expect(state.errors).toEqual([]);
});

test('login demo types its prompts, turns pages and can stop rotating', async ({ page }) => {
  await app(page, { signedOut: true });
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.clock.install();
  await page.goto('/#/login');

  const demo = page.getByRole('region', { name: '创作演示' });
  await expect(demo).toBeVisible({ timeout: 15000 });
  const prompt = demo.locator('.auth-preview-prompt > [aria-hidden]');
  const first = demo.getByRole('button', { name: '文生视频', exact: true });
  const second = demo.getByRole('button', { name: '图生视频', exact: true });
  await expect(first).toHaveAttribute('aria-pressed', 'true');
  await expect(prompt.locator('.is-typing')).toBeVisible();
  await expect(prompt).toHaveText('一辆复古电车驶过雨后的街道，镜头贴着路面缓缓推进。');
  await page.clock.runFor(7100);
  await expect(second).toHaveAttribute('aria-pressed', 'true');

  await demo.getByRole('button', { name: '暂停自动翻页' }).click();
  await page.getByRole('textbox', { name: '邮箱', exact: true }).focus();
  await page.mouse.move(0, 0);
  await page.clock.runFor(7100);
  await expect(second).toHaveAttribute('aria-pressed', 'true');

  const director = demo.getByRole('button', { name: 'AI 导演', exact: true });
  await director.click();
  await expect(director).toHaveAttribute('aria-pressed', 'true');
  const next = demo.getByRole('button', { name: '下一页创作演示' });
  await next.press('Enter');
  await expect(first).toHaveAttribute('aria-pressed', 'true');
  await expect(next).toBeFocused();
});

test('login demo stays static when reduced motion is requested', async ({ page }) => {
  await app(page, { signedOut: true });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.clock.install();
  await page.goto('/#/login');

  const demo = page.getByRole('region', { name: '创作演示' });
  const first = demo.getByRole('button', { name: '文生视频', exact: true });
  const prompt = demo.locator('.auth-preview-prompt > [aria-hidden]');
  await expect(prompt).toHaveText('一辆复古电车驶过雨后的街道，镜头贴着路面缓缓推进。');
  await expect(demo.locator('.auth-preview-caret')).toHaveCount(0);
  await expect(demo.getByRole('button', { name: '暂停自动翻页' })).toBeHidden();
  await page.clock.runFor(7100);
  await expect(first).toHaveAttribute('aria-pressed', 'true');

  await demo.getByRole('button', { name: '图生视频', exact: true }).click();
  await expect(prompt).toHaveText('让参考图里的海浪轻轻拍岸，镜头从近景拉远。');
});

test('wide login and registration keep their backdrop edge to edge in both themes', async ({ page }) => {
  await page.setViewportSize({ width: 1856, height: 896 });
  await page.route('**/api/submission-control', route => route.fulfill({ json: { registrationEnabled: true } }));
  await page.goto('/#/login');
  for (const route of ['login', 'register']) {
    await expect(page).toHaveURL(new RegExp(`#/${route}$`));
    const scene = page.locator(route === 'login' ? '.auth-scene:not(.auth-register)' : '.auth-scene.auth-register');
    await expect(scene.locator('form')).toBeVisible();
    await expect.poll(() => scene.evaluate(el => {
      const form = el.querySelector('form')!.getBoundingClientRect();
      const title = el.querySelector('h1')!.getBoundingClientRect();
      return form.width > 0 && form.right < title.left;
    })).toBe(true);
    const poster = await scene.evaluate(el => {
      const style = getComputedStyle(el, '::before');
      return [style.transform, style.maskImage, style.backgroundSize, parseFloat(style.width)];
    });
    expect(poster).toEqual(['none', 'none', 'cover', 1856]);
    await expect(scene).toHaveCSS('color-scheme', 'dark');
    await page.locator('.auth-nav .theme-toggle').click();
    await expect(scene).toHaveCSS('color-scheme', 'dark');
    if (route === 'login') await page.locator('.auth-switch').click();
  }
});

test('mobile and reduced motion login do not request background video',async({page})=>{
  await page.setViewportSize({width:390,height:844}); await page.emulateMedia({reducedMotion:'reduce'});
  const media: string[] = [];
  page.on('request', request => {
    if (request.resourceType() === 'media') media.push(request.url());
  });
  await page.route('**/api/submission-control',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({registrationEnabled:false})}));
  await page.goto('/#/login'); await page.waitForTimeout(1600);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('把想象，拍成电影。');
  await expect.poll(() => page.locator('.auth-shell').evaluate(el => getComputedStyle(el, '::before').backgroundImage)).toContain('sky-whale-poster');
  expect(media).toEqual([]); await expect(page.locator('.auth-wallpaper-video')).toHaveCount(0);
});

test('explicit logout stops pending saves across tabs and only removes the current creator’s draft', async ({ page, context }) => {
  await app(page);
  await page.goto('/#/create');
  const prompt = page.getByRole('textbox', { name: '文生视频提示词' });
  await prompt.fill('退出时应清除的草稿');
  const key = 'dreamina-draft-v1:browser-user';
  await expect.poll(() => page.evaluate(key => localStorage.getItem(key), key)).toContain('退出时应清除的草稿');
  await page.evaluate(() => localStorage.setItem('dreamina-draft-v1:other', '保留另一个账号的草稿'));
  const second = await context.newPage();
  await app(second);
  await second.goto('/#/create');
  const otherPrompt = second.getByRole('textbox', { name: '文生视频提示词' });
  await expect(otherPrompt).toHaveValue('退出时应清除的草稿');
  await second.locator('.workspace-account-trigger').click();
  await prompt.fill('不要让卸载时的自动保存写回');
  await second.getByRole('menuitem', { name: '退出登录' }).click();
  await expect(second).toHaveURL(/#\/login$/);
  await expect(page).toHaveURL(/#\/login$/);
  await expect(page.locator('.auth-card')).toBeVisible();
  expect(await page.evaluate(key => localStorage.getItem(key), key)).toBeNull();
  expect(await page.evaluate(() => localStorage.getItem('dreamina-draft-v1:other'))).toBe('保留另一个账号的草稿');
  await second.close();
  await page.route('**/api/auth/login', route => route.fulfill({ json: auth }));
  await page.getByLabel('邮箱', { exact: true }).fill(user.email);
  await page.getByPlaceholder('请输入密码').fill('browser-test-password');
  await page.getByRole('button', { name: '登录并开始创作' }).click();
  await expect(prompt).toBeEnabled();
  await expect(prompt).toHaveValue('');
});

test('switching accounts never restores another users local draft',async({page})=>{
  const state=await app(page);
  await page.goto('/#/create');
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toBeEnabled();
  await page.getByRole('textbox',{name:'文生视频提示词'}).fill('账号 A 私有草稿');
  await page.waitForTimeout(500);
  await page.evaluate(auth=>localStorage.setItem('dreamina_studio_session_auth',JSON.stringify({token:'other-token',user:{...auth.user,id:'other-user'}})),auth);
  await page.reload();
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toHaveValue('');
  await page.getByRole('textbox',{name:'文生视频提示词'}).fill('账号 B 草稿');
  await page.waitForTimeout(500);
  await page.evaluate(auth=>localStorage.setItem('dreamina_studio_session_auth',JSON.stringify(auth)),auth);
  await page.reload();
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toHaveValue('账号 A 私有草稿');
  expect(state.errors).toEqual([]);
});

test('unavailable IndexedDB warns and still restores text fallback',async({page})=>{
  await app(page);
  await page.addInitScript(()=>{Object.defineProperty(window,'indexedDB',{get(){throw new Error('Storage denied');}});});
  await page.goto('/#/create');
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toBeEnabled();
  await page.getByRole('textbox',{name:'文生视频提示词'}).fill('文字兜底');
  await expect(page.getByText('本机存储不足或不可用，素材可能无法恢复，请保留页面',{exact:true})).toBeVisible();
  await page.reload();
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toHaveValue('文字兜底');
});

test('expired media preview refreshes its signed link without losing the card',async({page})=>{
  const state=await app(page,{media:true});
  await page.route('**/expired.png',route=>route.fulfill({status:403,body:'expired'}));
  await page.route('**/fresh.png',route=>route.fulfill({contentType:'image/png',body:png}));
  await page.goto('/#/create');
  const card=page.getByRole('button',{name:/^打开「未归档」/});
  await card.scrollIntoViewIfNeeded();
  await expect(card.locator('img')).toHaveAttribute('src','/fresh.png');
  expect(state.requests.filter(path=>path==='/agent/runs/media')).toHaveLength(1);
  expect(state.errors).toEqual([]);
});

test('pagination and live generation updates preserve the loaded video cover', async ({ page }) => {
  const state = await app(page);
  let historyReads = 0;
  let clipReads = 0;
  let completed = false;
  let finishRun = () => {};
  const finished = new Promise<void>((resolve) => { finishRun = resolve; });
  const updatedRun = {
    id: 'generating-video', creationMode: 'single', taskType: 'text2video', mediaType: 'video',
    status: 'completed', stage: 'completed', createdAt: 2, updatedAt: 4, scenes: [],
    finalVideoUrl: '/api/outputs/new.webm?expires=4&signature=new',
  };
  const folder = (title: string, run: { status: string; id: string }) => ({
    kind: 'folder', id: `folder:${run.id}`, title, time: 3, summaryOnly: true, shotCount: 1,
    counts: { completed: Number(run.status === 'completed'), active: Number(run.status === 'generating'), failed: 0 },
    downloadCount: Number(run.status === 'completed'), covers: [run], runs: [run], plans: [],
  });
  const existingFolder = (signature: number) => folder('已有视频', {
    ...updatedRun, id: 'existing-video',
    finalVideoUrl: `/api/outputs/existing.webm?expires=${signature}&signature=${signature}`,
  });
  const counts = { all: 3, single: 3, director: 0, failed: 0 };
  await page.route('**/api/agent/history?*', (route) => {
    const cursor = new URL(route.request().url()).searchParams.get('cursor');
    historyReads += 1;
    return route.fulfill({ json: { counts, total: 3, nextCursor: cursor ? null : 'older', items: cursor
      ? [existingFolder(historyReads), folder('更早记录', { id: 'older-video', status: 'failed' })]
      : [existingFolder(historyReads), folder('正在生成', completed
        ? updatedRun : { ...updatedRun, status: 'generating', finalVideoUrl: '' })] } });
  });
  await page.route('**/api/agent/history/group?*', (route) => route.fulfill({
    json: { kind: 'folder', title: '已有视频', total: 1, runs: existingFolder(historyReads).runs, plans: [] },
  }));
  await page.route('**/api/agent/events', async (route) => {
    await finished;
    await route.fulfill({ contentType: 'text/event-stream', body: `event: agent_run\ndata: ${JSON.stringify(updatedRun)}\n\n` });
  });
  await page.route('**/api/outputs/*.webm?*', (route) => {
    if (new URL(route.request().url()).pathname.endsWith('/existing.webm')) clipReads += 1;
    return route.fulfill({ contentType: 'video/webm', body: previewClip });
  });

  await page.goto('/#/create');
  const cover = page.getByRole('button', { name: /打开「已有视频」/ });
  await cover.scrollIntoViewIfNeeded();
  const canvas = cover.locator('canvas');
  await expect(canvas).toBeVisible();
  await expect(cover.locator('video')).toHaveCount(0);
  expect(await canvas.evaluate((node: HTMLCanvasElement) => node.getContext('2d')!.getImageData(0, 0, 1, 1).data[2])).toBeGreaterThan(200);
  const original = await canvas.elementHandle();
  const originalClipReads = clipReads;

  await page.getByRole('button', { name: '加载更多文件夹' }).click();
  await expect(page.getByText('更早记录', { exact: true })).toBeVisible();
  await expect(page.getByText('0/1 已完成 · 1 个生成中', { exact: false })).toBeVisible();
  completed = true;
  finishRun();
  const newCover = page.getByRole('button', { name: /打开「正在生成」/ });
  await newCover.scrollIntoViewIfNeeded();
  await expect(newCover.locator('canvas')).toBeVisible();
  await expect(newCover.locator('.single-run-status')).toHaveCount(0);
  await expect(page.getByText('更早记录', { exact: true })).toBeVisible();
  expect(clipReads).toBe(originalClipReads);

  const readsBeforeFocus = historyReads;
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect.poll(() => historyReads).toBeGreaterThanOrEqual(readsBeforeFocus + 2);
  await expect(canvas).toBeVisible();
  expect(clipReads).toBe(originalClipReads);

  await page.getByRole('tab', { name: /我的文件夹/ }).click();
  await expect(page.getByText('更早记录', { exact: true })).toHaveCount(0);
  await expect(canvas).toBeVisible();
  expect(clipReads).toBe(originalClipReads);

  await cover.click();
  await page.getByRole('button', { name: '返回全部文件夹' }).click();
  await expect(canvas).toBeVisible();
  expect(await canvas.evaluate((node, first) => node === first, original)).toBe(true);
  expect(state.errors).toEqual([]);
});

test('each director task can stop its own automatic submissions from the preview or history', async ({ page }) => {
  await app(page);
  const actionId = 'coffee-plan';
  const conversationId = 'coffee-conversation';
  const key = `conversation:${conversationId}`;
  const stopped = new Set<string>();
  const stops: string[] = [];
  const shots = [0, 1].map((index) => ({ index, title: `咖啡镜头 ${index + 1}` }));
  const runs = () => shots.map(({ index, title }) => ({
    id: `coffee-run-${index}`, idea: title, status: 'generating', stage: 'generating', creationMode: 'single',
    taskType: 'text2video', mediaType: 'video', jimengModel: 'seedance2.0fast', duration: 5, ratio: '16:9',
    scenes: [], progress: 60, createdAt: 1, updatedAt: 1, idempotencyKey: `studio-plan:${actionId}:${index}`,
    autoRetry: { enabled: !stopped.has(`coffee-run-${index}`), stopped: stopped.has(`coffee-run-${index}`) },
  }));
  await page.route('**/api/agent/history?*', (route) => route.fulfill({ json: {
    counts: { all: 1, single: 0, director: 1, failed: 0 }, total: 1, nextCursor: null,
    items: [{ id: key, kind: 'director', title: '咖啡广告', summaryOnly: true, shotCount: 2,
      counts: { completed: 0, failed: 0, active: 2 }, covers: [], runs: [], plans: [] }],
  } }));
  await page.route('**/api/agent/history/group?*', (route) => route.fulfill({ json: {
    title: '咖啡广告', runs: runs().map((run) => ({ ...run, summaryOnly: true })),
    plans: [{ actionId, conversationId, conversationTitle: '咖啡广告', shots }],
  } }));
  await page.route(/\/api\/agent\/runs\/coffee-run-[01](?:[/?]|$)/, (route) => {
    const id = new URL(route.request().url()).pathname.split('/')[4];
    if (route.request().method() === 'PATCH') {
      expect(route.request().postDataJSON()).toEqual({ enabled: false });
      stopped.add(id);
      stops.push(id);
    }
    return route.fulfill({ json: runs().find((run) => run.id === id) });
  });

  await page.goto('/#/create');
  await page.getByRole('button', { name: /打开「咖啡广告」/ }).click();
  const cards = page.locator('.single-history-card');
  const preview = page.getByRole('complementary', { name: '任务信息' });
  const cancel = { name: '取消自动提交', exact: true };
  await expect(cards.getByRole('button', cancel)).toHaveCount(2);
  await cards.nth(0).getByRole('button', { name: '查看咖啡镜头 1' }).click();
  await preview.getByRole('button', cancel).click();
  await expect(preview.getByText('已取消自动提交')).toBeVisible();
  await expect(cards.nth(0).getByText('已取消自动提交')).toBeVisible();
  await expect(cards.nth(1).getByRole('button', cancel)).toBeEnabled();
  expect(stops).toEqual(['coffee-run-0']);
  await cards.nth(1).getByRole('button', cancel).click();
  await expect(cards.nth(1).getByText('已取消自动提交')).toBeVisible();
  expect(stops).toEqual(['coffee-run-0', 'coffee-run-1']);
  await expect(page.locator('.single-result-panel')).toContainText('咖啡镜头 1');
});

test('a folder shows one retry card and supports deleting selected cards and the folder', async ({ page }) => {
  const state = await app(page);
  const key = 'folder:browser-collection';
  const base = { status: 'failed', createdAt: 1, taskType: 'text2video', mediaType: 'video', duration: 5, scenes: [] };
  const original = { ...base, id: 'retry-original', idea: '重试中的视频' };
  let retry = { ...original, id: 'retry-attempt', createdAt: 2, autoRetryRootId: original.id,
    retryPending: true, finalVideoUrl: '' };
  let rows = [{ ...base, id: 'other-video', idea: '另一条视频' }, { ...base, id: 'keep-video', idea: '要保留的记录' }];
  let chainDeleted = false;
  let folderDeleted = false;
  const deletes: unknown[] = [];
  await page.route('**/api/agent/history?*', (route) => route.fulfill({
    json: {
      counts: { all: 1, single: 1, director: 0, failed: 1 }, total: 1, nextCursor: null,
      items: [{ id: folderDeleted ? 'folder:unfiled' : key, kind: 'folder',
        title: folderDeleted ? '未归档' : '广告素材', shotCount: rows.length + Number(!chainDeleted),
        counts: { completed: 0, failed: rows.length, active: 0 }, runs: [], covers: [] }],
    },
  }));
  await page.route('**/api/agent/history/group?*', (route) => route.fulfill({
    json: { title: '广告素材', total: rows.length + Number(!chainDeleted),
      runs: chainDeleted ? rows : [original, retry, ...rows] },
  }));
  await page.route('**/api/agent/history/delete', (route) => {
    const body = route.request().postDataJSON();
    deletes.push(body);
    chainDeleted = body.runIds.includes(retry.id);
    rows = rows.filter((run) => !body.runIds.includes(run.id));
    return route.fulfill({ json: { deleted: 2, runIds: ['retry-original', 'retry-attempt', 'other-video'] } });
  });
  await page.route('**/api/agent/folders?*', (route) => {
    expect(route.request().method()).toBe('DELETE');
    expect(new URL(route.request().url()).searchParams.get('key')).toBe(key);
    folderDeleted = true;
    return route.fulfill({ json: { moved: 1 } });
  });
  await page.route('**/api/agent/runs/retry-attempt*', (route) => {
    expect(new URL(route.request().url()).searchParams.has('follow_retry')).toBe(false);
    return route.fulfill({ json: retry });
  });
  await page.route('**/folder-retry.webm', (route) => route.fulfill({ contentType: 'video/webm', body: previewClip }));

  await page.goto('/#/create');
  await page.getByRole('button', { name: /打开「广告素材」/ }).click();
  const folder = page.locator('.history-folder-view');
  await expect(folder.locator('.single-history-card')).toHaveCount(3);
  await expect(folder.getByText('等待重试', { exact: true })).toBeVisible();
  retry = { ...retry, retryPending: false, status: 'completed', finalVideoUrl: '/folder-retry.webm' };
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(folder.getByText('等待重试', { exact: true })).toHaveCount(0);
  const result = folder.getByRole('button', { name: '查看重试中的视频', exact: true });
  await expect(result).toHaveCount(1);
  await result.click();
  await expect(page.locator('video[src*="folder-retry.webm"]')).toBeVisible();

  await folder.getByRole('button', { name: '批量整理' }).click();
  await folder.getByRole('button', { name: '选择重试中的视频', exact: true }).click();
  await folder.getByRole('button', { name: '选择另一条视频', exact: true }).click();
  await folder.getByRole('button', { name: '删除所选' }).click();
  expect(deletes).toEqual([]);
  await folder.getByRole('button', { name: '确认删除 2 条' }).click();
  await expect.poll(() => deletes).toEqual([{ groupKey: key, runIds: ['retry-attempt', 'other-video'] }]);
  await expect(page.getByText('已删除 2 条记录')).toBeVisible();
  await expect(folder.locator('.single-history-card')).toHaveCount(1);
  await folder.getByRole('button', { name: '删除文件夹', exact: true }).click();
  await folder.getByRole('button', { name: '确认删除文件夹', exact: true }).click();
  await expect(page.getByRole('button', { name: /打开「未归档」/ })).toBeVisible();
  await expect(page.getByText(/移到了「未归档」/)).toBeVisible();
  expect(state.errors).toEqual([]);
});

test('a director ZIP refreshes adopted takes and never saves a partial selection', async ({ page }, testInfo) => {
  const { errors } = await app(page);
  await page.addInitScript(() => Object.defineProperty(window, 'showSaveFilePicker', { value: undefined }));
  const title = '海岸短片';
  const video = (id: string, attempt: string, createdAt: number) => ({
    id, idea: id, idempotencyKey: 'studio-plan:coast:' + attempt, createdAt,
    taskType: 'text2video', mediaType: 'video', status: 'completed', scenes: [],
    finalVideoUrl: '/api/outputs/archive-' + id + '.webm',
  });
  const runs = [video('green', '0:r1', 3), video('blue', '0', 1), video('dawn', '1', 2)];
  let choice = 'green';
  const downloaded: string[] = [];
  page.on('download', download => downloaded.push(download.suggestedFilename()));
  await page.route('**/api/agent/history?*', route => route.fulfill({ json: {
    counts: { all: 1, director: 1, single: 0, failed: 0 }, total: 1, nextCursor: null,
    items: [{ id: 'conversation:coast', kind: 'director', title, summaryOnly: true, downloadCount: 2,
      shotCount: 2, counts: { completed: 2, active: 0, failed: 0 }, time: 3, covers: [], runs: [], plans: [] }],
  } }));
  await page.route('**/api/agent/history/group?*', route => route.fulfill({ json: {
    title, total: runs.length, runs,
    plans: [{ actionId: 'coast', conversationId: 'coast', title, shots: [
      { index: 0, title: '灯塔', videoPosition: 2, ...(choice ? { preferredRunId: choice } : { reselectTake: true }) },
      { index: 1, title: '日出', videoPosition: 1, preferredRunId: 'dawn' },
    ] }],
  } }));
  // All takes are decodable, silent 32x18 VP8 samples, three frames each at 5 fps.
  const clips = new Map([
    ['dawn.webm', await readFile('tests/browser/fixtures/take-red.webm')],
    ['blue.webm', previewClip],
    ['green.webm', await readFile('tests/browser/fixtures/take-green.webm')],
  ]);
  await page.route('**/api/outputs/archive-*.webm', route => route.fulfill({
    contentType: 'video/webm', body: clips.get(route.request().url().split('archive-').pop()!)!,
  }));
  await page.goto('/#/create');
  await page.getByRole('button', { name: /打开「海岸短片」/ }).click();
  const folder = page.locator('.history-folder-view');
  const archive = folder.getByRole('button', { name: /下载全部视频/ });
  await expect(archive).toBeEnabled();
  choice = '';
  await archive.click();
  await expect(folder.getByRole('alert')).toContainText(/灯塔.*重新选择/);
  expect(downloaded).toEqual([]);
  choice = 'blue';
  const ready = page.waitForEvent('download');
  await archive.click();
  const result = await ready;
  const media = unzipSync(await readFile(await result.path()));
  expect(downloaded).toEqual(['海岸短片.zip']);
  expect(Object.keys(media)).toEqual(['镜头01_日出.webm', '镜头02_灯塔.webm']);
  const [first, second] = Object.values(media).map(bytes => Buffer.from(bytes));
  expect(first.equals(clips.get('dawn.webm')!)).toBe(true);
  expect(second.equals(previewClip)).toBe(true);
  // An optional external editor check. The product exports the ZIP, not this edit.
  if (process.env.DS_QA_CONCAT === '1') {
    await writeFile(testInfo.outputPath('01.webm'), first);
    await writeFile(testInfo.outputPath('02.webm'), second);
    await writeFile(testInfo.outputPath('takes.txt'), "file '01.webm'\nfile '02.webm'\n");
    const options = { cwd: testInfo.outputDir, timeout: 10_000, windowsHide: true };
    execFileSync('ffmpeg', ['-v', 'error', '-nostdin', '-f', 'concat', '-safe', '1',
      '-i', 'takes.txt', '-c', 'copy', 'edit.webm'], options);
    const duration = execFileSync('ffprobe', ['-v', 'error', '-show_entries', 'format=duration',
      '-of', 'csv=p=0', 'edit.webm'], options);
    expect(Number(duration.toString())).toBeCloseTo(1.2, 3);
    const pixels = execFileSync('ffmpeg', ['-v', 'error', '-nostdin', '-i', 'edit.webm',
      '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'], options);
    const frameSize = 32 * 18 * 3;
    expect(pixels.length).toBe(frameSize * 6);
    const colors = Array.from({ length: 6 }, (_, i) => {
      const [r, g, b] = pixels.subarray(i * frameSize, i * frameSize + 3);
      return r > 230 && g < 20 && b < 20 ? 'red' : b > 230 && r < 20 && g < 20 ? 'blue' : 'unexpected';
    });
    expect(colors).toEqual(['red', 'red', 'red', 'blue', 'blue', 'blue']);
    console.log('External FFmpeg edit', duration.toString().trim(), 'seconds', colors.join(' '));
  }
  expect(errors).toEqual([]);
});

test('a director folder deletes a shot card with its retries and keeps other shots', async ({ page }) => {
  const { errors, requests } = await app(page);
  const key = 'conversation:director-test';
  const title = '导演小剧场';
  const base = { status: 'completed', createdAt: 2, taskType: 'text2video', mediaType: 'video', duration: 5, scenes: [] };
  const older = { ...base, id: 'director-attempt-1', idempotencyKey: 'studio-plan:plan-test:0', idea: '旧尝试',
    status: 'failed', createdAt: 1, error: '即梦反馈：第2张参考图涉及游戏IP，未通过本次版权审核。' };
  const latest = { ...base, id: 'director-attempt-2', idempotencyKey: 'studio-plan:plan-test:0:r1', idea: '要删除的镜头' };
  const remaining = { ...base, id: 'director-keep', idempotencyKey: 'studio-plan:plan-test:1', idea: '保留的镜头' };
  const plan = { actionId: 'plan-test', conversationId: 'director-test', title, shots: [{ index: 0 }, { index: 1 }] };
  let runs = [latest, older, remaining];
  const deletes: unknown[] = [];
  await page.route('**/api/agent/history?*', (route) => route.fulfill({ json: {
    counts: { all: 1, single: 0, director: 1, failed: 0 }, total: 1, nextCursor: null,
    items: [{ id: key, kind: 'director', title, summaryOnly: true, downloadCount: 0, shotCount: runs.includes(latest) ? 2 : 1,
      counts: { completed: runs.includes(latest) ? 2 : 1, failed: 0, active: 0 }, runs: [], covers: [], plans: [] }],
  } }));
  await page.route('**/api/agent/history/group?*', (route) => route.fulfill({
    json: { title, total: runs.length, runs, plans: [plan] },
  }));
  await page.route('**/api/agent/history/delete', (route) => {
    deletes.push(route.request().postDataJSON());
    if (deletes.length === 1) return route.fulfill({ status: 409, json: { detail: '镜头正在重试，请稍后再删除' } });
    runs = [remaining];
    return route.fulfill({ json: { deleted: 1, runIds: [older.id, latest.id] } });
  });

  await page.goto('/#/create');
  await page.getByRole('button', { name: /打开「导演小剧场」/ }).click();
  const folder = page.locator('.history-folder-view');
  await expect(folder.getByText('之前 1 次尝试')).toBeVisible();
  await folder.getByText('之前 1 次尝试').click();
  await expect(folder.getByText('第 1 次', { exact: true })).toBeVisible();
  await expect(folder.getByText(older.error)).toBeVisible();
  await folder.getByText('之前 1 次尝试').click();
  const remove = folder.getByRole('button', { name: '删除要删除的镜头', exact: true });
  const confirm = folder.getByRole('button', { name: '确认删除要删除的镜头', exact: true });
  await remove.click();
  expect(deletes).toEqual([]);
  await confirm.click();
  await expect(folder.getByRole('alert')).toContainText('镜头正在重试');
  await remove.click();
  await confirm.click();
  await expect(folder.getByRole('button', { name: '查看保留的镜头' })).toBeVisible();
  await expect(folder.getByRole('button', { name: '查看要删除的镜头' })).toHaveCount(0);
  await expect(folder.getByRole('button', { name: '查看旧尝试' })).toHaveCount(0);
  expect(deletes).toEqual(Array(2).fill({ groupKey: key, runIds: [latest.id] }));
  expect(requests).not.toContain(`/agent/runs/${latest.id}`);
  expect(errors).toEqual([]);
});

test('narrow screens keep frame order, retry and removal clear when one upload fails', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 740 });
  const { errors } = await app(page);
  const attempts: string[] = [];
  const billed: string[][] = [];
  await page.route('**/api/agent/uploads', route => {
    attempts.push(route.request().headers()['idempotency-key']);
    if (attempts.length === 1) return route.fulfill({ status: 400, json: { detail: '参考图片暂时无法读取，请重试。' } });
    return route.fulfill({ json: { id: `image-${attempts.length}`, mediaType: 'image' } });
  });
  await page.route('**/api/agent/runs', route => {
    if (route.request().method() === 'POST') billed.push(route.request().postDataJSON().imageNames);
    return route.fallback();
  });
  await page.goto('/#/create');
  await page.getByRole('tab', { name: '首尾帧' }).click();
  await page.getByRole('textbox', { name: '首尾帧提示词' }).fill('从清晨到日落');
  await page.locator('.single-clip-stage input[type=file]').first().setInputFiles(
    ['dusk.png', 'dawn.png'].map(name => ({ name, mimeType: 'image/png', buffer: png })));
  await expect(page.getByRole('button', { name: '将dusk.png前移' })).toBeDisabled();
  await expect(page.getByRole('button', { name: '将dawn.png后移' })).toBeDisabled();
  await page.getByRole('button', { name: '将dawn.png前移' }).click();
  const items = page.locator('.single-reference-item');
  await expect(items.first()).toContainText('dawn.png');
  await page.locator('.single-submit-button').click();
  const error = page.locator('.single-api-message');
  await expect(error).toContainText('参考图片暂时无法读取');
  await expect(items.getByText('已上传', { exact: true })).toHaveCount(1);
  expect(billed).toHaveLength(0);
  await items.getByRole('button', { name: '重试' }).click();
  await expect(items.getByText('已上传', { exact: true })).toHaveCount(2);
  await expect(error).toHaveCount(0);
  expect(await items.evaluateAll(nodes => nodes.every(node =>
    node.scrollWidth <= node.clientWidth + 1 &&
    Math.abs(node.querySelector('img')!.getBoundingClientRect().top
      - node.querySelector('.single-reference-remove')!.getBoundingClientRect().top) <= 5
  ))).toBe(true);
  await page.locator('.single-submit-button').click();
  await expect.poll(() => billed).toEqual([['dawn.png','dusk.png']]);
  expect(attempts).toHaveLength(3);
  expect(attempts[2]).toBe(attempts[0]);
  expect(errors).toEqual([]);
});

for (const delayed of [false, true]) {
  test('an older phone tab cannot restore removed frames on ' + (delayed ? 'upload completion' : 'page exit'), async ({ page, context }) => {
    const open = async (tab: Page) => {
      await app(tab);
      await tab.setViewportSize({ width: 350, height: 760 });
      await tab.goto('/#/create');
    };
    const prompt = (tab: Page) => tab.getByRole('textbox', { name: '首尾帧提示词' });
    const pick = (tab: Page, ...names: string[]) => tab.locator('.single-clip-stage input[type=file]').first()
      .setInputFiles(names.map(name => ({ name, mimeType: 'image/png', buffer: png })));
    const saved = (tab: Page) => tab.evaluate(() => {
      const draft = JSON.parse(localStorage.getItem('dreamina-draft-v1:browser-user') || 'null')?.draft;
      return draft?.references.map((ref: { name: string; uploadId: string }) => [ref.name, ref.uploadId]);
    });
    let release = () => {};
    const pending = new Promise<void>(resolve => { release = resolve; });
    let first = true;
    await open(page);
    await page.route('**/api/agent/uploads', async route => {
      const old = route.request().postDataBuffer()!.includes('old.png');
      if (old && first) {
        first = false;
        return route.fulfill({ status: 400, json: { detail: '请重试首帧' } });
      }
      if (old) await pending;
      return route.fulfill({ json: { id: old ? 'removed' : 'tail', mediaType: 'image' } });
    });
    await page.getByRole('tab', { name: '首尾帧' }).click();
    await prompt(page).fill('旧文案');
    await pick(page, 'old.png', 'tail.png');
    await page.locator('.single-submit-button').click();
    await expect.poll(() => saved(page)).toEqual([['old.png', ''], ['tail.png', 'tail']]);

    const editor = await context.newPage();
    await open(editor);
    await expect(prompt(editor)).toHaveValue('旧文案');
    if (delayed) {
      const started = page.waitForRequest('**/api/agent/uploads');
      await page.locator('.single-reference-item').getByRole('button', { name: '重试' }).click();
      await started;
    }
    await editor.getByRole('button', { name: '移除old.png' }).click();
    await prompt(editor).fill('新文案');
    await pick(editor, 'new.png');
    await editor.getByRole('button', { name: '将new.png前移' }).click();
    await expect.poll(() => saved(editor)).toEqual([['new.png', ''], ['tail.png', 'tail']]);
    if (delayed) {
      release();
      await expect(page.locator('.single-reference-item').getByText('已上传', { exact: true })).toHaveCount(2);
    }
    await page.goto('about:blank');

    const restored = await context.newPage();
    await open(restored);
    await expect(prompt(restored)).toHaveValue('新文案');
    await restored.route('**/api/agent/uploads', route => route.fulfill({ json: { id: 'new', mediaType: 'image' } }));
    const submitted = restored.waitForRequest(r => r.method() === 'POST' && r.url().endsWith('/api/agent/runs'));
    await restored.locator('.single-submit-button').click();
    expect((await submitted).postDataJSON()).toMatchObject({ imageNames: ['new.png', 'tail.png'], imageIds: ['new', 'tail'] });
  });
}

test('the workspace recovers its health indicator without clearing drafts or unrelated task errors', async ({ page }) => {
  const { errors } = await app(page);
  let healthy = false;
  let attempts = 0;
  await page.route('**/api/health', route => route.fulfill({ status: healthy ? 200 : 503, json: { status: healthy ? 'alive' : 'offline' } }));
  await page.route('**/api/agent/runs', route => {
    if (route.request().method() !== 'POST') return route.fallback();
    attempts += 1;
    return route.fulfill({ status: 400, json: { detail: '输出文件夹不存在或已删除，请重新选择' } });
  });
  await page.goto('/#/create');
  const dot = page.locator('.workspace-service-dot.offline');
  await expect(dot).toBeVisible();
  await expect(page.getByText(/可以继续编辑草稿/)).toBeVisible();
  const prompt = page.locator('.single-composer textarea').first();
  await prompt.fill('恢复网络后保留的创意');
  healthy = true;
  const online = () => page.evaluate(() => window.dispatchEvent(new Event('online')));
  await online();
  await expect(page.locator('.workspace-service-dot')).toHaveCount(0);
  await expect(page.getByText(/可以继续编辑草稿/)).toHaveCount(0);
  await expect(prompt).toHaveValue('恢复网络后保留的创意');
  expect(attempts).toBe(0);
  await page.locator('.single-submit-button').click();
  const problem = page.getByText(/输出文件夹不存在/);
  await expect(problem).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event('offline')));
  await expect(dot).toBeVisible();
  await online();
  await expect(dot).toHaveCount(0);
  await expect(problem).toBeVisible();
  expect(attempts).toBe(1);
  expect(errors).toEqual([]);
});

test('an accepted submission ignores a second tap and keyboard shortcut until the button returns to generate', async ({ page }) => {
  await app(page);
  const keys: string[] = [];
  await page.route('**/api/agent/runs', route => {
    const request = route.request();
    if (request.method() === 'POST') keys.push(request.headers()['idempotency-key']);
    return route.fallback();
  });
  await page.goto('/?desktop=1#/create');
  const prompt = page.locator('.single-composer textarea').first();
  await prompt.fill('水乡晨雾');
  const button = page.locator('.single-submit-button');
  await button.click();
  await expect(button).toHaveAccessibleName('已提交');
  await expect(button).toBeDisabled();
  await expect(prompt).toBeEditable();
  const position = (await button.boundingBox())!;
  await page.mouse.click(position.x + position.width / 2, position.y + position.height / 2);
  await prompt.press('Control+Enter');
  await expect(button).toHaveAccessibleName('生成');
  expect(keys).toHaveLength(1);
  await button.click();
  await expect.poll(() => keys.length).toBe(2);
  expect(keys[0]).toBeTruthy();
  expect(keys[1]).not.toEqual(keys[0]);
});

test('a slow balance read cannot overwrite a newer grant or block generation', async ({ page }) => {
  await app(page);
  const overview = (balance: number) => ({ balance, pricing: testPricing, transactions: [], packages: [] });
  await page.route('**/api/billing/me', route => route.fulfill({ json: overview(2) }));
  await page.goto('/#/create');
  const submit = page.locator('.single-submit-button');
  const balance = page.locator('.credit-header-button strong');
  await expect(balance).toHaveText('2');
  await page.locator('.single-composer textarea').first().fill('一叶小舟');
  await expect(submit).toHaveAccessibleName('积分不足');
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  let held = false;
  await page.route('**/api/billing/me', async route => {
    if (!held) {
      held = true;
      await gate;
      return route.fulfill({ json: overview(2) });
    }
    return route.fulfill({ json: overview(102) });
  });
  const focus = () => page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await focus();
  await expect.poll(() => held).toBe(true);
  const abandoned = page.waitForEvent('requestfailed', request => request.url().endsWith('/billing/me'));
  await focus();
  try {
    await expect(balance).toHaveText('102');
  } finally {
    release();
  }
  await abandoned;
  await expect(submit).toHaveAccessibleName('生成');
  await expect(balance).toHaveText('102');
});

test('a phone restores a long offline frame draft without charging twice after a lost response', async ({ page, context }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  const { errors, uploads } = await app(page);
  const attempts: { key: string, body: Record<string, unknown> }[] = [];
  let online = false;
  await page.route('**/api/agent/runs', route => {
    const request = route.request();
    if (request.method() !== 'POST') return route.fallback();
    attempts.push({ key: request.headers()['idempotency-key'], body: request.postDataJSON() });
    // The mock provider accepted every distinct key. Lose all replies until the reload.
    if (!online) return route.abort('connectionreset');
    return route.fallback();
  });
  await page.goto('/#/create');
  await page.getByRole('tab', { name: '首尾帧' }).click();
  const text = '从清晨到黄昏，镜头沿着河岸缓慢拉远。'.repeat(20);
  const prompt = page.getByRole('textbox', { name: '首尾帧提示词' });
  await context.setOffline(true);
  try {
    await expect(page.getByText(/可以继续编辑草稿/)).toBeVisible();
    await prompt.fill(text);
    await page.locator('.single-clip-stage input[type=file]').first().setInputFiles(
      ['dusk.png', 'dawn.png'].map(name => ({ name, mimeType: 'image/png', buffer: png })));
    await page.getByRole('button', { name: '将dawn.png前移' }).click();
    await expect(page.locator('.single-reference-item').first()).toContainText('dawn.png');
  } finally {
    await context.setOffline(false);
  }
  await expect(page.locator('.workspace-service-dot.offline')).toHaveCount(0);
  const submit = page.locator('.single-submit-button');
  await submit.click();
  await expect(page.locator('.single-api-message')).toContainText(/网络|重试/);
  expect(attempts).toHaveLength(3);
  const initial = attempts[0];
  expect(initial.body.idea).toBe(text);
  expect(initial.body.imageNames).toEqual(['dawn.png', 'dusk.png']);
  expect(new Set(attempts.map(attempt => attempt.key)).size).toBe(1);
  const oldCount = attempts.length;
  online = true;
  await page.reload();
  await expect(prompt).toHaveValue(text);
  await expect(page.locator('.single-reference-item').first()).toContainText('dawn.png');
  await submit.click();
  await expect.poll(() => attempts.length).toBe(oldCount + 1);
  expect(attempts[oldCount].body).toEqual(initial.body);
  expect(attempts[oldCount].key).toBe(initial.key);
  expect(uploads).toHaveLength(2);
  expect(errors).toEqual([]);
});

test('independent tabs share one unconfirmed submission and allow a new one after confirmation', async ({ page, context }) => {
  const second = await context.newPage();
  const tabs = [page, second];
  const keys: string[] = [];
  let release!: () => void;
  const replies = new Promise<void>(resolve => { release = resolve; });
  const fixtures = await Promise.all(tabs.map(async tab => {
    const fixture = await app(tab);
    await tab.route('**/api/agent/runs', async route => {
      if (route.request().method() !== 'POST') return route.fallback();
      keys.push(route.request().headers()['idempotency-key']);
      await replies;
      return route.fallback();
    });
    await tab.goto('/#/create');
    await tab.getByRole('textbox', { name: '文生视频提示词' }).fill('两个标签页同时提交同一草稿');
    return fixture;
  }));
  const submit = page.locator('.single-submit-button');
  try {
    await Promise.all(tabs.map(tab => tab.locator('.single-submit-button').click()));
    await expect.poll(() => keys.length).toBe(2);
    expect(keys[0]).toBeTruthy();
    expect(keys[1]).toBe(keys[0]);
  } finally {
    release();
  }
  for (const tab of tabs) await expect(tab.locator('.single-submit-button')).toHaveAccessibleName('已提交');
  await expect(submit).toHaveAccessibleName('生成');
  await submit.click();
  await expect.poll(() => keys.length).toBe(3);
  expect(keys[2]).not.toBe(keys[0]);
  for (const fixture of fixtures) expect(fixture.errors).toEqual([]);
});

test('a phone retries the same submission when a restored file needs a new upload ID', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  const { errors, uploads } = await app(page);
  const attempts: { key: string, ids: string[] }[] = [];
  await page.route('**/api/agent/runs', route => {
    const request = route.request();
    if (request.method() !== 'POST') return route.fallback();
    attempts.push({ key: request.headers()['idempotency-key'], ids: request.postDataJSON().imageIds });
    if (attempts.length <= 3) return route.abort('connectionreset');
    return attempts.length <= 5 ? route.fulfill({ json: {} }) : route.fallback();
  });
  await page.goto('/#/create');
  await page.getByRole('radio', { name: '图片', exact: true }).click();
  await page.getByRole('tab', { name: '图生图', exact: true }).click();
  const prompt = page.getByRole('textbox', { name: '图生图提示词' });
  await prompt.fill('恢复已上传的图片');
  const file = { name: 'image.png', mimeType: 'image/png', buffer: png };
  const picker = page.locator('.single-composer input[type=file]').first();
  await picker.setInputFiles(file);
  const submit = page.locator('.single-submit-button');
  await submit.click();
  await expect(page.locator('.single-api-message')).toContainText(/网络|重试/);
  expect(attempts).toHaveLength(3);
  await page.route('**/api/agent/uploads/uploaded-1', route => route.fulfill({ status: 404, body: '' }));
  await page.reload();
  await expect(prompt).toHaveValue('恢复已上传的图片');
  await submit.click();
  await expect.poll(() => attempts.length).toBe(4);
  expect(uploads).toHaveLength(2);
  expect(uploads[0]).toBeTruthy();
  expect(uploads[1]).toBe(uploads[0]);
  expect(attempts[0].ids).toEqual(['uploaded-1']);
  expect(attempts[3].ids).toEqual(['uploaded-2']);
  expect(attempts[3].key).toBe(attempts[0].key);
  await expect(page.locator('.single-api-message')).toContainText('任务编号');
  await page.reload();
  await expect(prompt).toHaveValue('恢复已上传的图片');
  await submit.click();
  await expect(page.locator('.single-api-message')).toContainText('任务编号');
  expect(attempts[4]).toEqual(attempts[3]);
  await page.locator('.single-reference-remove').click();
  await picker.setInputFiles(file);
  await submit.click();
  await expect.poll(() => attempts.length).toBe(6);
  expect(uploads[2]).not.toBe(uploads[0]);
  expect(attempts[5].ids).toEqual(['uploaded-3']);
  expect(attempts[5].key).not.toBe(attempts[0].key);
  expect(errors).toEqual([]);
});

test('unconfirmed keys survive same-tab reauthentication without restoring a signed-out draft or crossing accounts', async ({ page }) => {
  const { errors } = await app(page);
  const other = { token: 'other-token', user: { ...user, id: 'other-user', email: 'other@example.test' } };
  const attempts: string[] = [];
  await page.route('**/api/auth/login', route => route.fulfill({
    json: route.request().postDataJSON().email === user.email ? auth : other,
  }));
  await page.route('**/api/agent/runs', route => {
    if (route.request().method() !== 'POST') return route.fallback();
    attempts.push(route.request().headers()['idempotency-key']);
    return attempts.length < 3 ? route.fulfill({ json: {} }) : route.fallback();
  });
  const prompt = page.getByRole('textbox', { name: '文生视频提示词' });
  const submit = page.locator('.single-submit-button');
  async function changeTo(email: string) {
    await page.locator('.workspace-account-trigger').click();
    await page.getByRole('menuitem', { name: '退出登录' }).click();
    await expect(page).toHaveURL(/#\/login$/);
    await page.getByLabel('邮箱', { exact: true }).fill(email);
    await page.getByPlaceholder('请输入密码').fill('browser-test-password');
    await page.getByRole('button', { name: '登录并开始创作' }).click();
    await expect(prompt).toBeEnabled();
    await expect(prompt).toHaveValue('');
  }
  await page.goto('/#/create');
  for (const email of [other.user.email, user.email]) {
    await prompt.fill('同一提示词，请保留提交标识');
    await submit.click();
    await expect(page.locator('.single-api-message')).toContainText('任务编号');
    await changeTo(email);
  }
  await prompt.fill('同一提示词，请保留提交标识');
  await submit.click();
  await expect(submit).toHaveAccessibleName('已提交');
  expect(attempts).toHaveLength(3);
  expect(attempts[0]).not.toBe(attempts[1]);
  expect(attempts[0]).toBe(attempts[2]);
  await expect(submit).toHaveAccessibleName('生成');
  await submit.click();
  await expect.poll(() => attempts.length).toBe(4);
  expect(attempts[0]).not.toBe(attempts[3]);
  expect(errors).toEqual([]);
});

for (const unavailable of ['crypto', 'sessionStorage']) {
  test(`a malformed response retains the in-page retry key without ${unavailable}`, async ({ page }) => {
    const { errors } = await app(page);
    await page.addInitScript(name => Object.defineProperty(window, name, { value: undefined }), unavailable);
    const keys: string[] = [];
    await page.route('**/api/agent/runs', route => {
      if (route.request().method() !== 'POST') return route.fallback();
      keys.push(route.request().headers()['idempotency-key']);
      return keys.length === 1 ? route.fulfill({ json: {} }) : route.fallback();
    });
    await page.goto('/#/create');
    await page.getByRole('textbox', { name: '文生视频提示词' }).fill('保留当前页内重试标识');
    const submit = page.locator('.single-submit-button');
    await submit.click();
    await expect(page.locator('.single-api-message')).toContainText('任务编号');
    await expect(page.locator('.single-api-message')).toContainText('请保留此页');
    await submit.click();
    await expect.poll(() => keys.length).toBe(2);
    expect(keys[0]).toBeTruthy();
    expect(keys[1]).toBe(keys[0]);
    expect(errors).toEqual([]);
  });
}

for (const desktop of [false, true]) {
  test(`losing the selected folder does not create another charge after a lost reply on ${desktop ? 'desktop' : 'mobile'}`, async ({ page }) => {
    if (!desktop) await page.setViewportSize({ width: 360, height: 740 });
    const fixture = desktop ? await desktopSessionFixture(page) : await app(page);
    let offline = false;
    const attempts: { key: string, folder: string, cost: number }[] = [];
    await page.route('**/api/agent/folders', route => offline
      ? route.fulfill({ status: 503, json: { detail: '稍后重试' } })
      : route.fulfill({ json: { folders: [
        { key: 'folder:unfiled', name: '未归档', system: true, runCount: 0 },
        { key: 'folder:customer', name: '客户项目', runCount: 0 },
      ] } }));
    await page.route('**/api/agent/runs', route => {
      const request = route.request();
      if (request.method() !== 'POST') return route.fallback();
      const data = request.postDataJSON();
      attempts.push({ key: request.headers()['idempotency-key'], folder: data.folderKey || '', cost: data.maxCreditCost });
      return offline ? route.fallback() : route.abort('connectionreset');
    });
    const ready = page.waitForResponse('**/api/agent/folders');
    if ('login' in fixture) {
      await page.goto('/?desktop=1#/login');
      await fixture.login();
    } else {
      await page.goto('/#/create');
    }
    await ready;
    const folder = page.getByRole('button', { name: /输出文件夹：/ }).first();
    await folder.click();
    await page.getByRole('option', { name: /客户项目/ }).click();
    await expect(folder).toHaveAccessibleName('输出文件夹：客户项目');
    const prompt = page.locator('.single-composer textarea').first();
    const submit = page.locator('.single-submit-button');
    await prompt.fill('同一份客户委托，丢包后只提交一次');
    await submit.click();
    await expect(page.locator('.single-api-message')).toContainText(/网络|重试/);
    const count = attempts.length;
    expect(attempts[0]).toMatchObject({ folder: 'folder:customer', cost: 10 });
    expect(attempts[0].key).toBeTruthy();

    offline = true;
    const unavailable = page.waitForResponse('**/api/agent/folders');
    await page.reload();
    await unavailable;
    await expect(prompt).toHaveValue('同一份客户委托，丢包后只提交一次');
    await submit.click();
    await expect.poll(() => attempts.length).toBe(count + 1);
    expect(attempts[count]).toMatchObject({ folder: '', cost: 10 });
    expect(new Set(attempts.map(item => item.key)).size).toBe(1);
    expect(fixture.errors).toEqual([]);
  });
}

test('a retired submission needs a new deliberate click before a fresh charge', async ({ page }) => {
  const { errors } = await app(page);
  const keys: string[] = [];
  await page.route('**/api/agent/runs', route => {
    if (route.request().method() !== 'POST') return route.fallback();
    keys.push(route.request().headers()['idempotency-key']);
    if (keys.length > 2) return route.fallback();
    return route.fulfill({
      status: 409, headers: { 'X-Dreamina-Retired-Key': keys.length === 1 ? '0' : '1' },
      json: { detail: '请确认任务状态' },
    });
  });
  await page.goto('/#/create');
  const idea = '已删除任务不再收费';
  const prompt = page.getByRole('textbox', { name: '文生视频提示词' });
  await prompt.fill(idea);
  const submit = page.locator('.single-submit-button');
  const message = page.locator('.single-api-message');
  await submit.click();
  await expect(message).toContainText('请确认任务状态');
  await submit.click();
  await expect(message).toContainText('重新扣费');
  await expect(prompt).toHaveValue(idea);
  expect(keys).toEqual([keys[0], keys[0]]);
  await page.reload();
  await prompt.fill(idea);
  expect(keys).toHaveLength(2);
  await submit.click();
  await expect.poll(() => keys.length).toBe(3);
  expect(keys[2]).toBeTruthy();
  expect(keys[2]).not.toBe(keys[0]);
  expect(errors).toEqual([]);
});

test('a changed quote keeps the draft, asks before charging and retains the retry key', async ({ page }) => {
  const { errors } = await app(page);
  const attempts: { key: string, cost: number }[] = [];
  await page.route('**/api/agent/runs', async route => {
    const request = route.request();
    if (request.method() !== 'POST') return route.fallback();
    attempts.push({ key: request.headers()['idempotency-key'], cost: request.postDataJSON().maxCreditCost });
    if (attempts.length > 1) return route.fallback();
    return route.fulfill({
      status: 409, headers: { 'X-Required-Credits': '17' },
      json: { detail: '本次需要 17 积分。尚未扣分，请确认后重新提交。' },
    });
  });
  await page.goto('/#/create');
  const prompt = page.locator('.single-composer textarea').first();
  await prompt.fill('一朵白云');
  const submit = page.locator('.single-submit-button');
  await expect(submit).toContainText('10 积分');
  await submit.click();
  await expect(page.getByText(/尚未扣分/)).toBeVisible();
  await expect(submit).toContainText('17 积分');
  await expect(prompt).toHaveValue('一朵白云');
  expect(attempts).toHaveLength(1);
  expect(attempts[0].cost).toBe(10);
  await submit.click();
  await expect.poll(() => attempts.length).toBe(2);
  expect(attempts[1]).toEqual({ key: attempts[0].key, cost: 17 });
  expect(errors).toEqual([]);
});

test('the new Jimeng model menu and preview-only follow-ups display the applicable prices', async ({ page }) => {
  const { errors, requests } = await app(page);
  const run = {
    id: 'sample-video', idea: '即梦样片', creationMode: 'single',
    taskType: 'text2video', mediaType: 'video', jimengModel: 'novel_seedance2.5_draft',
    status: 'completed', resolution: '480p', duration: 5, createdAt: Date.now() / 1000,
    finalVideoUrl: '/api/outputs/sample.webm', scenes: [],
  };
  const folder = {
    kind: 'folder', id: 'folder:unfiled', title: '未归档', system: true, time: run.createdAt,
    summaryOnly: true, shotCount: 1, counts: { completed: 1, active: 0, failed: 0 },
    downloadCount: 1, covers: [run], runs: [run], plans: [],
  };
  await page.route('**/api/models/availability', (route) => route.fulfill({
    json: { enabled: {
      'novel_seedance2.5_draft': true,
      'novel_seedance2.5_final': true,
      'novel_video_upscale': true,
    } },
  }));
  await page.route('**/api/agent/history?*', (route) => route.fulfill({ json: {
    items: [folder], nextCursor: null, total: 1, counts: { all: 1, single: 1, director: 0, failed: 0 },
  } }));
  await page.route('**/api/agent/history/group?*', (route) => route.fulfill({ json: {
    ...folder, total: 1, summaryOnly: false,
  } }));
  await page.route('**/api/outputs/sample.webm', (route) =>
    route.fulfill({ contentType: 'video/webm', body: previewClip }));

  await page.goto('/#/create');
  const modelButton = page.getByRole('button', { name: /^模型：/ });
  await modelButton.click();
  await page.getByRole('menuitem', { name: /即梦新版/ }).click();
  await page.getByRole('option', { name: /Seedance 2.5 样片/ }).click();
  await expect(page.getByRole('button', { name: /模型：.*样片/ })).toBeVisible();
  await page.getByRole('button', { name: /打开「未归档」/ }).click();
  const card = page.locator('.single-history-card');
  await expect(card.getByRole('button', { name: '查看即梦样片' })).toBeVisible();
  await expect(card.getByRole('button', { name: /超分|转正片/ })).toHaveCount(0);
  await card.getByRole('button', { name: '查看即梦样片' }).click();
  const result = page.locator('.single-result-panel');
  const followUp = result.getByRole('button', { name: '转正片 / 超分' });
  const download = result.getByRole('button', { name: '下载 MP4' });
  const buttonStyle = (element: Element) => {
    const style = getComputedStyle(element);
    return [style.backgroundColor, style.color, style.minHeight, style.borderRadius];
  };
  await expect(followUp).toBeVisible();
  expect(await followUp.evaluate(buttonStyle)).toEqual(await download.evaluate(buttonStyle));
  await followUp.click();
  const panel = result.getByRole('dialog', { name: '后续处理' });
  await expect(panel.getByRole('button', { name: '转为正片 · 420 积分' })).toBeVisible();
  await expect(panel.getByRole('button', { name: '开始超分 · 10 积分' })).toBeVisible();
  await panel.getByLabel('目标分辨率').selectOption('4k');
  await expect(panel.getByRole('button', { name: '开始超分 · 40 积分' })).toBeVisible();
  await panel.getByLabel('版本').selectOption('standard');
  await expect(panel.getByRole('option', { name: '4K', exact: true })).toHaveCount(0);
  await expect(panel.getByRole('button', { name: '开始超分 · 20 积分' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(panel).toHaveCount(0);
  await followUp.click();
  await expect(panel.getByRole('button', { name: '开始超分 · 20 积分' })).toBeVisible();
  expect(requests.filter((path) => path.includes('/follow-ups'))).toEqual([]);
  const quotes: number[] = [];
  const followUpKeys: string[] = [];
  await page.route('**/api/agent/runs/sample-video/follow-ups', (route) => {
    followUpKeys.push(route.request().headers()['idempotency-key']);
    quotes.push(route.request().postDataJSON().maxCreditCost);
    if (quotes.length === 2) return route.fulfill({
      status: 409, headers: { 'X-Dreamina-Retired-Key': '1' }, json: { detail: '原任务已删除' },
    });
    return route.fulfill({
      status: 409, headers: { 'X-Required-Credits': '35' },
      json: { detail: '本次需要 35 积分。尚未扣分，请确认后重新提交。' },
    });
  });
  await panel.getByRole('button', { name: '开始超分 · 20 积分' }).click();
  await expect(panel.getByRole('alert')).toContainText('尚未扣分');
  await expect(panel.getByRole('button', { name: '开始超分 · 35 积分' })).toBeVisible();
  await expect(panel.getByRole('button', { name: '转为正片 · 420 积分' })).toBeVisible();
  expect(quotes).toEqual([20]);
  await page.keyboard.press('Escape');
  await followUp.click();
  await panel.getByRole('button', { name: '开始超分 · 35 积分' }).click();
  await expect.poll(() => quotes).toEqual([20, 35]);
  expect(followUpKeys[1]).toBe(followUpKeys[0]);
  await expect(panel.getByRole('alert')).toContainText('重新扣费');
  expect(quotes).toHaveLength(2);
  await panel.getByRole('button', { name: '开始超分 · 35 积分' }).click();
  await expect.poll(() => quotes).toEqual([20, 35, 35]);
  expect(followUpKeys[2]).toBeTruthy();
  expect(followUpKeys[2]).not.toBe(followUpKeys[0]);
  expect(errors).toEqual([]);
});

async function openImageResults(page: Page) {
  await app(page);
  const downloads: string[] = [];
  page.on('download', (download) => downloads.push(download.suggestedFilename()));
  const images = ['/api/outputs/result-1.png', '/api/outputs/result-2.png'];
  const run = {
    id: 'image-preview', idea: '双图预览', creationMode: 'single',
    taskType: 'text2image', mediaType: 'image', status: 'completed', ratio: '1:1',
    generateNum: 2, createdAt: Date.now() / 1000,
    scenes: [{ status: 'completed', mediaUrls: images }],
  };
  const folder = {
    kind: 'folder', id: 'folder:unfiled', title: '未归档', system: true, time: run.createdAt,
    shotCount: 1, counts: { completed: 1, active: 0, failed: 0 }, downloadCount: 1,
    covers: [run], runs: [run], plans: [],
  };
  await page.route('**/api/agent/history?*', (route) => route.fulfill({ json: {
    items: [folder], nextCursor: null, total: 1, counts: { all: 1, single: 1, director: 0, failed: 0 },
  } }));
  await page.route('**/api/agent/history/group?*', (route) => route.fulfill({ json: { ...folder, total: 1 } }));
  await page.route('**/api/agent/runs/image-preview', (route) => route.fulfill({ json: run }));
  await page.route('**/api/outputs/result-*.png', (route) => route.fulfill({ contentType: 'image/png', body: png }));

  await page.goto('/#/create');
  await page.getByRole('button', { name: /打开「未归档」/ }).click();
  await page.getByRole('button', { name: '查看双图预览' }).click();
  await expect(page.locator('.single-image-download').nth(1)).toBeEnabled();
  return { images, downloads };
}

test('clicking a generated image opens its original without triggering download', async ({ page }) => {
  const { images, downloads } = await openImageResults(page);
  const tile = page.locator('.single-image-result').nth(1);
  const trigger = tile.getByRole('button', { name: '查看大图：生成结果 2' });
  await tile.getByRole('img', { name: '生成结果 2' }).click();
  const dialog = page.getByRole('dialog', { name: '生成结果 2' });
  const original = dialog.getByRole('img', { name: '生成结果 2' });
  await expect(original).toHaveAttribute('src', images[1]);
  await expect.poll(() => original.evaluate((node: HTMLImageElement) => node.naturalWidth)).toBeGreaterThan(0);
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
  expect(downloads).toEqual([]);

  const saving = page.waitForEvent('download');
  await tile.getByRole('button', { name: '下载', exact: true }).click();
  expect((await saving).suggestedFilename()).toBe('双图预览_02.png');
  await expect(dialog).toHaveCount(0);
});

for (const phase of ['signature', 'image']) {
  test('a late preview ' + phase + ' response cannot start a download in the next account', async ({ page }) => {
    const { images, downloads } = await openImageResults(page);
    const other = { token: 'other-token', user: { ...user, id: 'other-user', email: 'other@example.test' } };
    await page.route('**/api/auth/login', route => route.fulfill({ json: other }));
    await page.route('**/api/agent/history?*', route => route.fulfill({ json: {
      items: [], nextCursor: null, total: 0, counts: { all: 0, single: 0, director: 0, failed: 0 },
    } }));
    const path = phase === 'signature' ? '/api/agent/runs/image-preview' : images[1];
    let resume = () => {};
    const pending = new Promise<void>(resolve => { resume = resolve; });
    const events: string[] = [];
    page.on('requestfailed', request => { if (request.url().endsWith(path)) events.push('cancelled'); });
    page.on('download', () => events.push('downloaded'));
    await page.route('**' + path, async route => {
      await pending;
      await route.fallback();
    });
    const started = page.waitForRequest('**' + path);
    await page.locator('.single-image-download').nth(1).click();
    await started;
    await page.locator('.workspace-account-trigger').click();
    await page.getByRole('menuitem', { name: '退出登录' }).click();
    await page.getByLabel('邮箱', { exact: true }).fill(other.user.email);
    await page.getByPlaceholder('请输入密码').fill('browser-test-password');
    await page.getByRole('button', { name: '登录并开始创作' }).click();
    await expect(page.getByRole('textbox', { name: '文生视频提示词' })).toBeEnabled();
    resume();
    await expect.poll(() => events).toEqual(['cancelled']);
    expect(downloads).toEqual([]);
  });
}

test('preview download survives token refresh, spins for the transfer and can retry after failure', async ({ page }) => {
  await app(page);
  const run = {
    id: 'video-download', idea: '下载测试视频', creationMode: 'single',
    taskType: 'text2video', mediaType: 'video', status: 'completed', resolution: '720p',
    duration: 5, createdAt: Date.now() / 1000, finalVideoUrl: '/api/outputs/preview.webm', scenes: [],
  };
  const folder = {
    kind: 'folder', id: 'folder:unfiled', title: '未归档', system: true, time: run.createdAt,
    shotCount: 1, counts: { completed: 1, active: 0, failed: 0 }, downloadCount: 1,
    covers: [run], runs: [run], plans: [],
  };
  await page.route('**/api/agent/history?*', (route) => route.fulfill({ json: {
    items: [folder], nextCursor: null, total: 1, counts: { all: 1, single: 1, director: 0, failed: 0 },
  } }));
  await page.route('**/api/agent/history/group?*', (route) => route.fulfill({ json: { ...folder, total: 1 } }));
  await page.route('**/api/outputs/preview.webm', (route) =>
    route.fulfill({ contentType: 'video/webm', body: previewClip }));
  await page.route('**/api/agent/runs/video-download', (route) => route.fulfill({
    json: { ...run, finalVideoUrl: '/api/outputs/file.webm' },
  }));

  let failTransfer = () => {};
  const firstTransfer = new Promise<void>((resolve) => { failTransfer = resolve; });
  let completeTransfer = () => {};
  const secondTransfer = new Promise<void>((resolve) => { completeTransfer = resolve; });
  let downloads = 0;
  await page.route('**/api/outputs/file.webm', async (route) => {
    downloads += 1;
    if (downloads === 1) {
      await firstTransfer;
      return route.fulfill({ status: 503 });
    }
    await secondTransfer;
    return route.fulfill({ contentType: 'video/webm', body: previewClip });
  });

  await page.goto('/#/create');
  await page.getByRole('button', { name: /打开「未归档」/ }).click();
  await page.getByRole('button', { name: '查看下载测试视频' }).click();
  const result = page.locator('.single-result-panel');
  const download = result.getByRole('button', { name: '下载 MP4' });
  await expect(download).toBeEnabled();
  await page.route('**/api/auth/refresh', route => route.fulfill({ json: { ...auth, token: 'renewed-token' } }));
  const activeRefresh = page.waitForResponse(response =>
    response.url().includes('/agent/runs?active=true') && response.request().headers().authorization === 'Bearer renewed-token');
  await page.evaluate(() => window.dispatchEvent(new Event('online')));
  await activeRefresh;
  await expect(result.getByText('下载测试视频')).toBeVisible();
  await download.click();
  const busy = result.getByRole('button', { name: '下载中…' });
  try {
    await expect.poll(() => downloads).toBe(1);
    await expect(busy).toBeDisabled();
    await expect(busy).toHaveAttribute('aria-busy', 'true');
    await expect(busy.locator('svg.spin')).toBeVisible();
  } finally {
    failTransfer();
  }
  await expect(download).toBeEnabled();
  await expect(result.getByRole('alert')).toContainText('下载失败（HTTP 503）');

  const saving = page.waitForEvent('download');
  await download.click();
  try {
    await expect.poll(() => downloads).toBe(2);
    await expect(busy).toBeDisabled();
  } finally {
    completeTransfer();
  }
  const saved = await saving;
  expect(await saved.failure()).toBeNull();
  expect(saved.suggestedFilename()).toBe('下载测试视频.webm');
  await expect(download).toBeEnabled();
  await expect(result.getByText('已开始下载，可在浏览器下载记录中查看位置')).toBeVisible();
  await expect(result.getByRole('alert')).toHaveCount(0);
});

test('a saved download folder receives previews and history ZIPs across page reloads', async ({ page }) => {
  await app(page);
  await mockAccount(page);
  // Replace the OS dialog while keeping real browser directory handles, storage and writes.
  await page.addInitScript(() => {
    Object.defineProperty(window, 'showDirectoryPicker', {
      configurable: true,
      async value(options: { mode: string }) {
        if (options.mode !== 'readwrite') throw Error('Expected write access');
        const root = await navigator.storage.getDirectory();
        return root.getDirectoryHandle('作品下载', { create: true });
      },
    });
    Object.defineProperty(window, 'showSaveFilePicker', {
      configurable: true,
      value() { throw Error('The preferred folder should bypass the ZIP save dialog'); },
    });
  });
  const run = {
    id: 'saved-folder-video', idea: '下载影片', creationMode: 'single', taskType: 'text2video',
    mediaType: 'video', status: 'completed', duration: 5, createdAt: 1,
    finalVideoUrl: '/api/outputs/folder-download.webm', scenes: [],
  };
  const folder = {
    kind: 'folder', id: 'folder:unfiled', title: '未归档', system: true, time: 1,
    shotCount: 1, counts: { completed: 1, active: 0, failed: 0 }, downloadCount: 1,
    covers: [run], runs: [run], plans: [],
  };
  await page.route('**/api/agent/history?*', (route) => route.fulfill({
    json: { items: [folder], nextCursor: null, total: 1, counts: { all: 1, single: 1, director: 0, failed: 0 } },
  }));
  await page.route('**/api/agent/history/group?*', (route) => route.fulfill({ json: { ...folder, total: 1 } }));
  await page.route('**/api/agent/runs/saved-folder-video', (route) => route.fulfill({ json: run }));
  await page.route('**/api/outputs/folder-download.webm', (route) =>
    route.fulfill({ contentType: 'video/webm', body: previewClip }));

  await page.goto('/#/profile');
  const location = page.getByRole('region', { name: '下载位置' });
  await location.getByRole('button', { name: '选择文件夹' }).click();
  await expect(location.getByRole('status')).toHaveText('作品下载');
  await page.reload();
  await expect(location.getByRole('status')).toHaveText('作品下载');

  await page.getByRole('button', { name: '返回创作台' }).click();
  await page.getByRole('button', { name: /打开「未归档」/ }).click();
  await page.getByRole('button', { name: '查看下载影片' }).click();
  const result = page.locator('.single-result-panel');
  const download = result.getByRole('button', { name: '下载 MP4' });
  await download.click();
  await expect(result.getByText('已保存到「作品下载」')).toBeVisible();
  await download.click();
  await expect(result.getByText('已保存到「作品下载」')).toBeVisible();

  const bulk = page.locator('.history-folder-view');
  await bulk.getByRole('button', { name: '下载文件夹内全部结果（1 条，ZIP）' }).click();
  await expect(bulk.getByText('已保存到「作品下载」')).toBeVisible();
  const files = await page.evaluate(async () => {
    const root = await navigator.storage.getDirectory();
    const directory = await root.getDirectoryHandle('作品下载');
    return Promise.all(['下载影片.webm', '下载影片 (2).webm', '未归档.zip'].map(async (name) => {
      const file = await (await directory.getFileHandle(name)).getFile();
      return [...new Uint8Array(await file.arrayBuffer())];
    }));
  });
  expect(Buffer.from(files[0])).toEqual(previewClip);
  expect(Buffer.from(files[1])).toEqual(previewClip);
  expect(Buffer.from(unzipSync(Uint8Array.from(files[2]))['01_下载影片.webm'])).toEqual(previewClip);

  await page.goto('/#/profile');
  await location.getByRole('button', { name: '恢复默认' }).click();
  await expect(location.getByRole('status')).toHaveText('浏览器默认');
  await page.reload();
  await expect(location.getByRole('status')).toHaveText('浏览器默认');
});

test('the model submenu scrolls to the bottom with the mouse wheel', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 475 });
  await app(page);
  await page.route('**/api/models/availability', (route) => route.fulfill({
    json: { enabled: {
      'novel_seedance2.5': true, 'novel_seedance2.5_flash': true, 'novel_seedance2.5_draft': true,
      'novel_seedance2.0_vip': true, 'novel_seedance2.0fast_vip': true, 'novel_seedance2.0mini': true,
      'novel_wan3.0': true, 'novel_happyhorse1.1': true, novel_pixverse_v7: true,
    } },
  }));
  await page.goto('/#/create');
  await page.getByRole('button', { name: /^模型：/ }).click();
  await page.getByRole('menuitem', { name: /即梦新版/ }).click();
  const list = page.getByRole('listbox', { name: /即梦新版/ }).locator('.single-dropdown-option-list');
  const last = list.getByRole('option', { name: /PixVerse/ });
  await expect.poll(() => list.evaluate((element) => element.scrollHeight - element.clientHeight)).toBeGreaterThan(0);
  await expect(last).not.toBeInViewport({ ratio: 1 });
  await list.getByRole('option', { name: /seedance/i }).first().hover();
  await page.mouse.wheel(0, 1200);
  await expect.poll(() => list.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  await expect(last).toBeInViewport({ ratio: 0.95 });
  await last.click();
  await expect(page.getByRole('button', { name: /模型：.*PixVerse/i })).toBeVisible();
});

test('an admin can preview, color, send and review a top banner below the editor', async ({ page }) => {
  const adminAuth = { ...auth, user: { ...user, role: 'admin' } };
  const previousBanner = {
    batchId: 'previous', title: '已发送公告', message: '上一条横幅正文',
    notifiedUsers: 1, pendingUsers: 0, recipientUserId: user.id, sentAt: 1,
  };
  const sentBanners = [previousBanner];
  await app(page, { signedOut: true });
  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
  }, adminAuth);
  await page.route('**/api/auth/refresh', (route) => route.fulfill({ json: adminAuth }));
  await page.route(/\/api\/admin\/(agent\/runs|credit-transactions)(\?|$)/,
    (route) => route.fulfill({ json: [] }));
  await page.route('**/api/admin/users', (route) => route.fulfill({ json: [user] }));
  await page.route('**/api/admin/notifications/banners?*', (route) =>
    route.fulfill({ json: { items: sentBanners, hasMore: false } }));
  await page.route('**/api/admin/notifications', async (route) => {
    const payload = route.request().postDataJSON();
    expect(payload).toMatchObject({
      presentation: 'banner', audience: 'all', expectedRecipientCount: 1, title: '维护公告', message: '今晚维护',
      actionLabel: '查看详情', actionPath: '#/credits', bannerColor: '#8b3589',
    });
    sentBanners.unshift({ ...payload, batchId: 'new', notifiedUsers: 1, pendingUsers: 1, sentAt: 2 });
    await route.fulfill({ json: { notifiedUsers: 1 } });
  });

  await page.goto('/#/admin');
  await page.getByRole('button', { name: '通知发送', exact: true }).click();
  await page.getByText('顶部横幅', { exact: true }).click();
  await page.getByText('全站用户', { exact: true }).click();
  await page.getByLabel('通知标题').fill('维护公告');
  await page.getByLabel('通知正文').fill('今晚维护');
  await page.getByLabel('按钮文字').fill('查看详情');
  await page.getByLabel('跳转链接').fill('#/credits');
  const color = page.getByLabel('横幅颜色');
  await color.fill('#327a3b');
  await page.getByRole('button', { name: '恢复默认' }).click();
  await expect(page.getByText('默认渐变')).toBeVisible();
  await color.fill('#8b3589');
  const preview = page.getByRole('complementary', { name: '用户端预览' });
  await expect(preview.getByText('维护公告')).toBeVisible();
  await expect(preview.getByText('查看详情')).toBeVisible();
  await expect(preview.locator('.site-notification-banner')).toHaveCSS('background-color', 'rgb(139, 53, 137)');
  const editorBounds = await page.getByRole('region', { name: '编辑顶部横幅' }).boundingBox();
  const previewBounds = await preview.boundingBox();
  expect(previewBounds!.y).toBeGreaterThan(editorBounds!.y + editorBounds!.height);
  expect(previewBounds!.width).toBeGreaterThan(editorBounds!.width - 80);
  const history = page.getByRole('region', { name: '已发送横幅' });
  await expect(history.getByText('上一条横幅正文')).toBeVisible();
  expect((await history.boundingBox())!.y).toBeGreaterThan(previewBounds!.y + previewBounds!.height);
  const send = page.getByRole('button', { name: '发送全站横幅' });
  await send.click();
  await expect(page.getByRole('alert')).toHaveText('发送全站通知前，请先确认接收范围。');
  await page.getByRole('checkbox', { name: '确认发送给 1 位正常账号' }).check();
  await send.click();
  await expect(page.getByRole('status')).toHaveText('横幅已发送给 1 位用户。');
  await expect(history.getByText('今晚维护')).toBeVisible();
  await expect(history.locator('.site-notification-banner')).toHaveCSS('background-color', 'rgb(139, 53, 137)');
  await history.getByRole('combobox', { name: '选择已发送横幅' }).selectOption('previous');
  await expect(history.getByText('上一条横幅正文')).toBeVisible();
  await expect(history.getByText(/0 位未关闭/)).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test('a reconnect catches a missed demotion and credit change without an auth refresh loop', async ({ page }) => {
  const { errors } = await app(page, { signedOut: true });
  const admin = { ...auth, user: { ...user, role: 'admin' } };
  const changed = { token: 'new-role', user: { ...user, creditBalance: 205 } };
  let current = admin;
  let refreshes = 0;
  await page.addInitScript(value => localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(value)), admin);
  await page.route('**/api/auth/refresh', route => {
    ++refreshes;
    return route.fulfill({ json: current });
  });
  await page.route('**/api/billing/me', route => route.fulfill({ json: { balance: current.user.creditBalance, pricing: testPricing } }));
  await page.route('**/api/notifications/stream?**', route => route.fulfill({
    contentType: 'text/event-stream',
    body: `event: session\ndata: ${JSON.stringify({ role: current.user.role, creditBalance: current.user.creditBalance })}\n\n`,
  }));
  await page.goto('/#/admin');
  await expect(page.locator('.admin-menu')).toBeVisible();
  await expect.poll(() => refreshes).toBeGreaterThan(0);
  const initial = refreshes;
  current = changed;
  await expect(page).toHaveURL(/#\/create$/, { timeout: 10000 });
  await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('dreamina_studio_session_auth')!).user.creditBalance)).toBe(205);
  await page.waitForResponse(response => response.url().includes('/notifications/stream') && response.request().headers().authorization === 'Bearer new-role');
  expect(refreshes).toBe(initial + 1);
  expect(errors).toEqual([]);
});

test('a top banner appears live and stays dismissed on another device', async ({ page, browser, baseURL }) => {
  const banner = { id: 'banner-1', title: '维护公告', message: '今晚维护', actionLabel: '查看详情', actionPath: '#/credits', bannerColor: '#8b3589' };
  let published = false;
  let dismissed = false;
  let simulateFailure = true;
  let finishDismissal: () => void;
  const dismissalGate = new Promise<void>((resolve) => { finishDismissal = resolve; });
  async function mockBanner(target: Page) {
    const { errors } = await app(target);
    await target.route('**/api/notifications/banner', (route) =>
      route.fulfill({ json: published && !dismissed ? banner : null }));
    await target.route('**/api/notifications/stream?**', (route) => route.fulfill({
      contentType: 'text/event-stream',
      body: published ? 'event: banner\ndata: {}\n\n' : ': heartbeat\n\n',
    }));
    await target.route('**/api/notifications/banner/banner-1/dismiss', async (route) => {
      if (simulateFailure) return route.fulfill({ status: 503, json: { detail: 'retry' } });
      await dismissalGate;
      dismissed = true;
      return route.fulfill({ status: 204 });
    });
    return errors;
  }
  const pageErrors = await mockBanner(page);
  // This test checks the sheen and that reduced motion turns it off.
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  const initial = page.waitForResponse('**/api/notifications/banner');
  await page.goto('/#/create');
  await initial;
  const view = page.getByRole('region', { name: '横幅通知' });
  await expect(view).toHaveCount(0);
  published = true;
  await expect(view.getByText('维护公告')).toBeVisible();
  const renderedBanner = view.locator('.site-notification-banner');
  await expect(renderedBanner).toHaveCSS('background-color', 'rgb(139, 53, 137)');
  const animationName = () => renderedBanner.evaluate((element) => getComputedStyle(element, '::before').animationName);
  await expect.poll(animationName).toBe('site-notification-banner-sheen');
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await expect.poll(animationName).toBe('none');
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await view.getByRole('link', { name: '查看详情' }).click();
  await expect(page).toHaveURL(/#\/credits$/);
  await expect(view).toBeVisible();
  await view.getByRole('button', { name: '关闭横幅通知' }).click();
  await expect(view.getByRole('alert')).toHaveText('未能保存关闭状态，请重试。');
  simulateFailure = false;
  const saved = page.waitForResponse('**/api/notifications/banner/banner-1/dismiss');
  try {
    await view.getByRole('button', { name: '关闭横幅通知' }).click();
    await expect(view).toHaveCount(0);
    const refresh = page.waitForResponse('**/api/notifications/banner');
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    expect(await (await refresh).json()).toMatchObject({ id: banner.id });
    await expect(view).toHaveCount(0);
  } finally {
    finishDismissal!();
  }
  expect((await saved).status()).toBe(204);
  expect(pageErrors).toEqual([]);

  const secondDevice = await browser.newContext({ baseURL, viewport: { width: 390, height: 844 } });
  try {
    const otherPage = await secondDevice.newPage();
    await mockBanner(otherPage);
    const freshLoad = otherPage.waitForResponse('**/api/notifications/banner');
    await otherPage.goto('/#/create');
    expect(await (await freshLoad).json()).toBeNull();
    await expect(otherPage.getByRole('region', { name: '横幅通知' })).toHaveCount(0);
  } finally {
    await secondDevice.close();
  }
});

test('admin filters users, confirms role changes and treats a grant as successful if the stats refresh fails', async ({ page }) => {
  const admin = { ...auth, user: { ...user, id: 'operator', role: 'super_admin' } };
  const list = Array.from({ length: 32 }, (_, i) => ({ ...user,
    email: `member-${i}@example.test`, id: `member-${i}`, name: `创作者 ${i}`, createdAt: 1 + i }));
  let mutations = 0;
  await app(page, { signedOut: true });
  await page.addInitScript(value => localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(value)), admin);
  await page.route('**/api/auth/refresh', route => route.fulfill({ json: admin }));
  await page.route('**/api/admin/users', route => route.fulfill({ json: list }));
  await page.route('**/api/admin/agent/status', route => route.fulfill({ status: 503, json: { detail: '暂不可用' } }));
  await page.route('**/api/admin/stats', route => mutations
    ? route.fulfill({ status: 503, json: { detail: '暂不可用' } })
    : route.fulfill({ json: { totalUsers: 32, agentRuns: 13, videoAgentRuns: 9, imageAgentRuns: 4, failedAgentRuns: 1 } }));
  await page.route('**/api/admin/users/member-6/credits', route => {
    mutations++;
    list[6].creditBalance += 100;
    return route.fulfill({ json: { user: list[6], transaction: { id: 'tx-grant' } } });
  });
  await page.goto('/#/admin');
  await expect(page.getByText('视频 9 · 图片 4 · 失败 1')).toBeVisible();
  await expect(page.getByText(/任务状态未能更新/)).toBeVisible();
  await page.getByRole('button', { name: '用户管理', exact: true }).click();
  const table = page.locator('.admin-user-table');
  await expect(table.locator('.user-row:not(.user-row-head)')).toHaveCount(25);
  await page.getByRole('button', { name: '下一页' }).click();
  await expect(table.locator('.user-row:not(.user-row-head)')).toHaveCount(7);
  await page.getByLabel('搜索用户', { exact: true }).fill('MEMBER-6@');
  await expect(table.locator('.user-row:not(.user-row-head)')).toHaveCount(1);
  await page.getByRole('button', { name: '设为管理员', exact: true }).click();
  await expect(page.getByRole('dialog')).toContainText(list[6].email);
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: '加积分', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByLabel('增加积分')).toBeFocused();
  await dialog.getByLabel('增加积分').fill('0');
  await dialog.getByRole('button', { name: '确认加积分' }).click();
  await expect(dialog.getByRole('alert')).toContainText('整数积分');
  await dialog.getByLabel('增加积分').fill('100');
  await dialog.getByRole('button', { name: '确认加积分' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText(/操作已生效/)).toBeVisible();
  await expect(page.getByText(/已给 member-6/)).toBeVisible();
  await expect(table.locator('.user-credit-balance')).toHaveText('10,100');
  expect(mutations).toBe(1);
  for (const width of [320, 768, 901, 1024]) {
    await page.setViewportSize({ width, height: 660 });
    await expect.poll(() => table.evaluate(node => {
      const identity = node.querySelector('.user-identity')!;
      return Math.max(node.getBoundingClientRect().right - innerWidth, node.scrollWidth - node.clientWidth,
        identity.scrollWidth - identity.clientWidth);
    })).toBeLessThanOrEqual(1);
  }
});

test('account pool distinguishes simulation and missing activity from real CLI failures on narrow screens', async ({ page }) => {
  const admin = { ...auth, user: { ...user, role: 'super_admin' } };
  await app(page, { signedOut: true });
  await page.addInitScript(value => localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(value)), admin);
  await page.route('**/api/auth/refresh', route => route.fulfill({ json: admin }));
  await page.route('**/api/admin/agent/config', route => route.fulfill({ json: { jimengMode: 'mock' } }));
  await page.route('**/api/admin/jimeng/accounts', route => route.fulfill({ json: {
    summary: { total: 1, dispatchable: 1, officialReady: 0, available: 0, active: 1, busy: 1 },
    accounts: [{ id: 'demo', region: 'hk', displayName: '短剧测试', enabled: false, dispatchState: 'disabled',
      novelActive: 1, lastUsedAt: null, lastHealthAt: null }],
  } }));
  await page.goto('/#/admin');
  await page.getByRole('button', { name: '即梦账号', exact: true }).click();
  await page.setViewportSize({ width: 320, height: 660 });
  const pool = page.locator('.jimeng-pool-panel');
  await expect(pool).toContainText('模拟生成无需授权');
  await expect(pool).toContainText('最近检测：暂无');
  await expect(pool.locator('.jimeng-pool-heading')).toContainText('1 个账号可接单');
  await expect(pool.getByRole('button', { name: '删除' })).toBeDisabled();
  await expect.poll(() => pool.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
});

test('admin user activity refreshes separately from sign-in data', async ({ page }) => {
  const adminAuth = { ...auth, user: { ...user, role: 'admin' } };
  const lastLoginAt = Date.UTC(2026, 10, 20, 12) / 1000;
  const latestActivity = lastLoginAt + 3 * 86400;
  let lastActiveAt = lastLoginAt;

  await app(page, { signedOut: true });
  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
  }, adminAuth);
  await page.route('**/api/auth/refresh', (route) => route.fulfill({ json: adminAuth }));
  await page.route('**/api/admin/users', (route) => route.fulfill({
    json: [{ ...user, loginCount: 7, lastLoginAt, lastActiveAt }],
  }));
  await page.route(/\/api\/admin\/(agent\/runs|credit-transactions)(\?|$)/,
    (route) => route.fulfill({ json: [] }));
  await page.clock.install();
  await page.goto('/#/admin');
  await page.getByRole('button', { name: '用户管理', exact: true }).click();

  const table = page.locator('.admin-user-table');
  const row = table.locator('.user-row').filter({ hasText: user.email });
  const [loginLabel, activityLabel] = await page.evaluate((timestamps) => timestamps.map((timestamp) => (
    new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
      .format(new Date(timestamp * 1000))
  )), [lastLoginAt, latestActivity]);
  await expect(table.getByRole('columnheader', { name: /^最近活跃/ })).toBeVisible();
  await expect(row.getByText(loginLabel, { exact: true })).toHaveCount(1);
  await expect(row.getByText('7', { exact: true })).toBeVisible();

  lastActiveAt = latestActivity;
  await page.clock.fastForward(30000);
  await expect(row.getByText(activityLabel, { exact: true })).toBeVisible();
  await expect(row.getByText(loginLabel, { exact: true })).toHaveCount(0);
  await expect(row.getByText('7', { exact: true })).toBeVisible();
});

test('the director admin can choose an exact model ID discovered for a draft API key', async ({ page }) => {
  const adminAuth = { ...auth, user: { ...user, role: 'super_admin' } };
  const apiKey = 'sk-test-catalog-key';
  const model = 'deepseek/Pro-Alternate';
  const path = '**/api/admin/studio-agent/gateway';
  await app(page, { signedOut: true });
  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
  }, adminAuth);
  await page.route('**/api/auth/refresh', (route) => route.fulfill({ json: adminAuth }));
  await page.route(/\/api\/admin\/(users|agent\/runs|credit-transactions)(\?|$)/,
    (route) => route.fulfill({ json: [] }));
  await page.route('**/api/admin/providers/status', (route) => route.fulfill({
    json: { minimax: {}, ark: {}, comfyui: { queued: 0, running: [] } },
  }));
  await page.route('**/api/admin/studio-agent/instructions', (route) => route.fulfill({
    json: { instructions: 'AI 导演的测试提示词', isCustom: false },
  }));
  await page.route(path, (route) => route.fulfill({
    json: { enabled: false, model: 'deepseek-v4-pro', apiKeySet: false, baseUrl: 'https://example.test/v1' },
  }));
  await page.route(path + '/models', (route) => {
    expect(route.request().postDataJSON()).toEqual({ apiKey });
    return route.fulfill({ json: { models: [model, 'deepseek-v4-flash'] } });
  });
  await page.route(path + '/test', (route) => {
    expect(route.request().postDataJSON()).toEqual({ apiKey, model });
    return route.fulfill({ json: { model, protocol: 'Chat Completions' } });
  });
  await page.goto('/#/admin');
  await page.getByRole('button', { name: '服务配置', exact: true }).click();
  await page.getByRole('tab', { name: 'AI 导演', exact: true }).click();
  const gateway = page.locator('section').filter({ has: page.getByText('AI 导演 · 无审查', { exact: true }) }).last();
  const catalog = gateway.getByRole('button', { name: '读取可用模型' });
  await expect(catalog).toBeDisabled();
  await gateway.getByLabel('无审查模型 API Key').fill(apiKey);
  await catalog.click();
  await gateway.getByLabel('当前密钥可用的模型').selectOption(model);
  await expect(gateway.getByLabel('无审查模型 ID')).toHaveValue(model);
  await gateway.getByRole('button', { name: '测试连接' }).click();
  await expect(gateway.getByRole('status')).toContainText('Chat Completions');
});

test('admin users show uploaded avatars and fall back to initials', async ({ page }) => {
  const adminAuth = { ...auth, user: { ...user, role: 'admin' } };
  const avatarPath = `/api/auth/avatars/${user.id}`;
  let avatarVersion = 1;
  await app(page, { signedOut: true });
  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
  }, adminAuth);
  await page.route('**/api/auth/refresh', (route) => route.fulfill({ json: adminAuth }));
  await page.route(/\/api\/admin\/(agent\/runs|credit-transactions)(\?|$)/,
    (route) => route.fulfill({ json: [] }));
  await page.route('**/api/admin/users', (route) => route.fulfill({
    json: [
      { ...user, avatarUrl: `${avatarPath}?v=${avatarVersion}` },
      { ...user, id: 'other-user', name: 'No Avatar', email: 'other@example.com' },
    ],
  }));
  await page.route(`**${avatarPath}?*`, (route) => (
    new URL(route.request().url()).searchParams.get('v') === '1'
      ? route.fulfill({ status: 404 })
      : route.fulfill({ contentType: 'image/png', body: png })
  ));

  await page.goto('/#/admin');
  await page.getByRole('button', { name: '用户管理', exact: true }).click();
  const row = page.locator('.admin-user-table .user-row').filter({ hasText: user.email });
  const avatar = row.locator('.user-avatar');
  await expect(avatar).toHaveText('B');
  await expect(page.locator('.user-row').filter({ hasText: 'other@example.com' }).locator('.user-avatar')).toHaveText('N');

  avatarVersion = 2;
  await page.getByRole('button', { name: '同步数据' }).click();
  const image = avatar.locator('img');
  await expect(image).toHaveAttribute('src', `${avatarPath}?v=2`);
  await expect.poll(() => image.evaluate((element) => (element as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
});

test('manual refund needs evidence and a fresh task review after a conflict', async ({ page }) => {
  const adminAuth = { ...auth, user: { ...user, role: 'super_admin' } };
  const owner = { ...user, id: 'held-owner', email: 'creator@example.test' };
  const run = {
    id: 'held-01', userId: owner.id, userEmail: owner.email, status: 'failed',
    stage: 'manual_reconciliation', idea: '等待上游确认', createdAt: 1_760_000_040,
    updatedAt: 1_760_000_042.125, creditCost: 30, creditChargedAt: 1_760_000_041, creditRefund: 0,
    jimengModel: 'seedance2.0fast', taskType: 'text2video', ratio: '16:9', duration: 5,
    scenes: [{ id: 'scene-1', number: 1, status: 'queued', accountId: 'worker-1' }],
  };
  const reviewedAt = run.updatedAt + 1;
  const requests: unknown[] = [];
  await app(page, { signedOut: true });
  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
  }, adminAuth);
  await page.route('**/api/auth/refresh', (route) => route.fulfill({ json: adminAuth }));
  await page.route('**/api/admin/users', (route) => route.fulfill({ json: [owner] }));
  await page.route('**/api/admin/credit-transactions*', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/admin/agent/runs?*', (route) => route.fulfill({ json: [run] }));
  await page.route('**/api/admin/agent/runs/held-01/confirm-undelivered', async (route) => {
    requests.push(route.request().postDataJSON());
    if (requests.length === 1) {
      run.updatedAt += 10;
      return route.fulfill({ status: 409, json: { detail: '任务已变，请重新核对' } });
    }
    run.stage = 'manual_refunded';
    run.creditRefund = run.creditCost;
    return route.fulfill({ json: run });
  });
  await page.goto('/#/admin');
  await page.getByRole('button', { name: '任务管理', exact: true }).click();
  const panel = page.getByRole('region', { name: '用户任务记录' });
  const open = panel.getByRole('button', { name: '核实未交付' });
  await expect(open).toBeVisible({ timeout: 3500 });
  await page.setViewportSize({ width: 390, height: 844 });
  await open.click();
  const review = panel.getByRole('group', { name: '人工核对退款' });
  await expect(review).toContainText(owner.email);
  await expect(review).toContainText('worker-1');
  const submit = review.getByRole('button', { name: '确认退回 30 积分' });
  const reason = review.getByRole('textbox', { name: '核实依据' });
  const verified = review.getByRole('checkbox');
  await expect(submit).toBeDisabled();
  await verified.check();
  await reason.fill('   ');
  await expect(submit).toBeDisabled();
  await reason.fill('此版核对不得用于新版本');
  run.scenes[0].accountId = '';
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await expect(panel.getByText('缺少生成账号，请先核对任务记录')).toBeVisible();
  await expect(review).toHaveCount(0);
  await expect(open).toHaveCount(0);
  run.scenes[0].accountId = 'worker-2';
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await open.click();
  await expect(review).toContainText('worker-2');
  await expect(verified).not.toBeChecked();
  await expect(reason).toHaveValue('');
  await verified.check();
  await reason.fill('账号切换时作废');
  run.scenes[0].accountId = 'worker-3';
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await expect(open).toBeVisible();
  await open.click();
  await expect(review).toContainText('worker-3');
  await expect(verified).not.toBeChecked();
  await expect(reason).toHaveValue('');
  await verified.check();
  await reason.fill('新版本时作废');
  run.updatedAt = reviewedAt;
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await expect(open).toBeVisible();
  await open.click();
  await expect(verified).not.toBeChecked();
  await expect(reason).toHaveValue('');
  await verified.check();
  await reason.fill('  逐项核对 QA-01  ');
  await expect(submit).toBeInViewport();
  expect(await review.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  expect(requests).toHaveLength(0);
  await submit.click();
  await expect(page.getByText('任务已变，请重新核对', { exact: false }).first()).toBeVisible();
  await expect(open).toBeVisible();
  await open.click();
  await expect(verified).not.toBeChecked();
  await expect(reason).toHaveValue('');
  await reason.fill('重新核对 QA-02');
  await verified.check();
  await submit.click();
  await expect(panel.getByText('已退 30 积分', { exact: true })).toBeVisible();
  await expect(open).toHaveCount(0);
  await expect(review).toHaveCount(0);
  expect(requests).toEqual([
    { confirmedUndelivered: true, reason: '逐项核对 QA-01', expectedCreditCost: 30, expectedUpdatedAt: reviewedAt, expectedAccountId: 'worker-3' },
    { confirmedUndelivered: true, reason: '重新核对 QA-02', expectedCreditCost: 30, expectedUpdatedAt: reviewedAt + 10, expectedAccountId: 'worker-3' },
  ]);
});

test('admin tasks collapse frequent submitters and keep expanded tasks visible through refreshes', async ({ page }) => {
  const adminAuth = { ...auth, user: { ...user, role: 'super_admin' } };
  const busyUser = { ...user, id: 'busy-user', name: '频繁提交用户', email: 'busy@example.com' };
  const otherUser = { ...user, id: 'other-user', name: '其他用户', email: 'other@example.com' };
  const run = (owner: typeof user, order: number, status: string) => ({
    id: `${owner.id}-${order}`, userId: owner.id, userEmail: owner.email, status,
    idea: `${owner.name}任务 ${order}`, createdAt: 1_760_000_000 + order * 60,
    jimengModel: 'seedance2.0fast', taskType: 'text2video', ratio: '16:9', duration: 5,
    error: status === 'failed' ? '测试生成错误' : null,
  });
  let runs = [
    run(busyUser, 5, 'generating'), run(otherUser, 4, 'completed'),
    run(busyUser, 3, 'failed'), run(otherUser, 2, 'completed'), run(busyUser, 1, 'completed'),
  ];
  await app(page, { signedOut: true });
  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
  }, adminAuth);
  await page.route('**/api/auth/refresh', (route) => route.fulfill({ json: adminAuth }));
  await page.route('**/api/admin/users', (route) => route.fulfill({ json: [busyUser, otherUser] }));
  await page.route(/\/api\/admin\/(credit-transactions)(\?|$)/,
    (route) => route.fulfill({ json: [] }));
  await page.route('**/api/admin/agent/runs?*', (route) => route.fulfill({ json: runs }));

  await page.goto('/#/admin');
  await page.getByRole('button', { name: '任务管理', exact: true }).click();
  const panel = page.getByRole('region', { name: '用户任务记录' });
  const group = panel.locator('.admin-task-group');
  const summary = group.locator(':scope > summary');
  await expect(summary).toContainText('3 条任务');
  await expect(summary).toContainText('进行中 1');
  await expect(summary).toContainText('失败 1');
  await expect(group).toHaveJSProperty('open', false);
  await expect(panel.getByText('频繁提交用户任务 5', { exact: true })).not.toBeVisible();
  await expect(panel.locator('.admin-task-list > article .admin-task-idea')).toHaveText(['其他用户任务 4', '其他用户任务 2']);

  await summary.press('Enter');
  await expect(group.locator('.admin-task-idea')).toHaveText(['频繁提交用户任务 5', '频繁提交用户任务 3', '频繁提交用户任务 1']);
  await group.getByRole('article').filter({ hasText: '频繁提交用户任务 3' }).getByText('查看完整提交内容').click();
  await expect(group.getByText('失败原因：测试生成错误')).toBeVisible();
  runs = [run(busyUser, 6, 'queued'), ...runs];
  await expect(summary).toContainText('4 条任务', { timeout: 10_000 });
  await expect(group.getByText('频繁提交用户任务 6')).toBeVisible();
  await expect(group.getByText('失败原因：测试生成错误')).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await summary.click();
  await expect(group.getByText('频繁提交用户任务 6')).not.toBeVisible();
  await panel.getByRole('combobox', { name: '筛选任务状态' }).selectOption('failed');
  await expect(group).toHaveCount(0);
  await expect(panel.getByText('频繁提交用户任务 3')).toBeVisible();
});

test('an admin can update recharge pricing and the credits page shows the saved price', async ({ page }) => {
  const adminAuth = { ...auth, user: { ...user, role: 'admin' } };
  const pricing = { id: 'starter_100', label: 'Standard', credits: 100, priceCny: 8, originalPriceCny: 12 };
  const saved = { ...pricing, credits: 120, priceCny: 9.25, originalPriceCny: null };
  let current = { ...pricing, originalPriceCny: pricing.originalPriceCny as number | null };
  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
  }, adminAuth);
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api', '');
    switch (path) {
      case '/auth/refresh':
        return route.fulfill({ json: adminAuth });
      case '/billing/me':
        return route.fulfill({ json: {
          balance: 1000, transactions: [], packages: [current],
        } });
      case '/admin/users':
      case '/admin/agent/runs':
      case '/admin/credit-transactions':
      case '/notifications':
        return route.fulfill({ json: [] });
      case '/admin/pricing':
        return route.fulfill({ json: {
          videoModels: {}, imageModels: {}, imageUpscale: {}, videoResolutionMultipliers: {}, multiframePer5Seconds: 15,
        } });
      case '/notifications/stream':
        return route.fulfill({ contentType: 'text/event-stream', body: ': heartbeat\n\n' });
      case '/admin/recharge-packages/starter_100':
        expect(route.request().method()).toBe('PUT');
        expect(route.request().postDataJSON()).toEqual({ credits: 120, priceCny: '9.25', originalPriceCny: null });
        current = saved;
        return route.fulfill({ json: saved });
      default:
        return route.fulfill({ json: {} });
    }
  });

  await page.goto('/#/admin');
  await page.getByRole('button', { name: /积分与充值/ }).first().click();
  await page.getByRole('tab', { name: '充值套餐' }).click();
  const form = page.getByRole('form', { name: 'Standard' });
  await form.getByLabel('到账积分').fill('120');
  await form.getByLabel('售价（元）').fill('9.25');
  await form.getByLabel('划线原价（选填）').fill('');
  await form.getByRole('button', { name: '保存' }).click();
  await expect(form.getByRole('status')).toHaveText('已保存');
  await page.goto('/#/credits');
  await expect(page.getByText('1元≈12.97积分', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '暂未开放购买' })).toBeDisabled();
});

test('credits keep the real balance during a partial outage and load older transactions without replacing it', async ({ page }) => {
  await app(page);
  await page.setViewportSize({ width: 360, height: 720 });
  const overview = {
    balance: 27, redeemRechargeEnabled: true, hasMoreTransactions: true,
    rechargeProductUrls: { plan: 'https://shop.example.test/package' },
    packages: [{ id: 'plan', label: '体验包', credits: 100, priceCny: 8 }],
    transactions: [{ id: 'latest', type: 'debit', amount: -3, balanceAfter: 27, description: '第一张图', createdAt: 2 }],
  };
  await page.route('**/api/submission-control', route => route.fulfill({ status: 503, json: { detail: '维护中' } }));
  await page.route('**/api/billing/me', route => route.fulfill({ json: overview }));
  await page.route('**/api/billing/transactions?before=latest', route => route.fulfill({
    json: { hasMoreTransactions: false, transactions: [
      { id: 'earlier', type: 'bonus', amount: 30, balanceAfter: 30, description: '很早的注册奖励', createdAt: 1 },
    ] },
  }));
  await page.goto('/#/credits');
  const balance = page.locator('.credits-balance-display strong');
  await expect(balance).toHaveText('27');
  await expect(page.getByText(/暂时无法确认充值状态/)).toBeVisible();
  await expect(page.getByRole('link', { name: '去购买' })).toHaveCount(0);
  await expect(page.getByText('1元≈12.5积分')).toBeVisible();
  const more = page.getByRole('button', { name: '加载更早的流水' });
  await more.click();
  await expect(more).toHaveCount(0);
  await expect(page.getByText('很早的注册奖励')).toBeVisible();
  await expect(page.locator('.credit-ledger-list article')).toHaveCount(2);
  await expect(balance).toHaveText('27');
  const contact = page.getByRole('button', { name: '联系客服', exact: true });
  await contact.click();
  await expect(page.getByRole('button', { name: '关闭联系方式' })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(page.getByRole('button', { name: '复制群号' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(contact).toBeFocused();
  await page.route('**/api/submission-control', route => route.fulfill({ json: { rechargeEnabled: true } }));
  await page.getByRole('button', { name: '刷新余额' }).click();
  await expect(page.getByRole('link', { name: '去购买' })).toBeVisible();
  await page.route('**/api/billing/me', route => route.fulfill({ status: 503, json: { detail: '维护中' } }));
  await page.getByRole('button', { name: '刷新余额' }).click();
  await expect(page.getByText('上次读取的余额')).toBeVisible();
  await expect(balance).toHaveText('27');
  await expect(page.getByRole('link', { name: '去购买' })).toHaveCount(0);
  await page.reload();
  await expect(balance).toHaveText('—');
  await expect(page.locator('.credit-header-button strong')).toHaveText('—');
  await expect(page.getByText('暂无积分流水。')).toHaveCount(0);
});

test('a shop code can be recovered from checkout and redeemed from the mobile credits page', async ({ page, context }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const code = `DS-${'A'.repeat(32)}`;
  const productUrl = 'https://shop.example.test/item/example';
  const paidOrderUrl = 'https://cashier.example.test/success/example';
  const lookupUrl = 'https://wzyp.cn/order';
  const overview = {
    redeemRechargeEnabled: true,
    rechargeProductUrls: { starter_50: productUrl },
    packages: [{ id: 'starter_50', label: 'Light', credits: 50, priceCny: 2.5 }],
    balance: 10,
    transactions: [],
  };
  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
  }, auth);
  await context.route(productUrl, (route) => route.fulfill({
    contentType: 'text/html; charset=utf-8',
    body: `<a href="${paidOrderUrl}">模拟付款成功</a>`,
  }));
  await context.route(paidOrderUrl, (route) => route.fulfill({ contentType: 'text/html; charset=utf-8', body: '<h1>付款成功</h1>' }));
  await context.route(lookupUrl, (route) => route.fulfill({ contentType: 'text/html; charset=utf-8', body: '<h1>订单查询</h1>' }));
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api', '');
    switch (path) {
      case '/auth/refresh': return route.fulfill({ json: auth });
      case '/billing/me': return route.fulfill({ json: overview });
      case '/notifications': return route.fulfill({ json: [] });
      case '/notifications/stream': return route.fulfill({ contentType: 'text/event-stream', body: ': heartbeat\n\n' });
      case '/billing/redeem': {
        if (route.request().postDataJSON().code === 'missing-code') {
          return route.fulfill({ status: 404, json: { detail: '兑换码不存在，请核对订单中的内容' } });
        }
        expect(route.request().postDataJSON()).toEqual({ code });
        const transaction = { id: 'code-transaction', type: 'recharge', amount: 50, description: '兑换码到账', createdAt: 1 };
        return route.fulfill({ json: { transaction, billing: { ...overview, balance: 60, transactions: [transaction] } } });
      }
      default: return route.fulfill({ json: {} });
    }
  });
  await page.goto('/#/credits');
  const redeem = page.getByRole('region', { name: '兑换积分' });
  await expect(redeem.getByText('付款后需要手动兑换。兑换成功后，积分立即到账。')).toBeVisible();
  await expect(redeem.getByRole('listitem')).toHaveCount(3);
  const purchase = page.getByRole('link', { name: '去购买', exact: true });
  await expect(purchase).toHaveAttribute('href', productUrl);
  await expect(purchase).toHaveAttribute('target', '_blank');
  const findCode = page.getByRole('link', { name: '已付款？找兑换码' });
  await expect(redeem.getByRole('link', { name: '订单查询' })).toHaveAttribute('href', lookupUrl);
  const checkoutOpened = context.waitForEvent('page');
  await purchase.click();
  const checkout = await checkoutOpened;
  const simulatePayment = checkout.getByRole('link', { name: '模拟付款成功' });
  await expect(simulatePayment).toBeVisible();
  expect(await checkout.evaluate(() => window.opener === null && document.referrer === '')).toBe(true);
  await simulatePayment.click();
  await expect(checkout).toHaveURL(paidOrderUrl);
  await expect(checkout.getByRole('heading', { name: '付款成功' })).toBeVisible();
  await page.bringToFront();
  await findCode.click();
  await expect(checkout).toHaveURL(paidOrderUrl);
  expect(context.pages()).toHaveLength(2);

  await checkout.close();
  const lookupOpened = context.waitForEvent('page');
  await findCode.click();
  const lookup = await lookupOpened;
  await expect(lookup).toHaveURL(lookupUrl);
  await expect(lookup.getByRole('heading', { name: '订单查询' })).toBeVisible();
  await lookup.close();

  await expect(page.getByText('1元=20积分', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: /首充/ })).toHaveCount(0);
  await redeem.getByText('已付款却没到账？', { exact: true }).click();
  await redeem.getByRole('button', { name: '联系充值客服' }).click();
  await page.getByRole('button', { name: '关闭联系方式' }).click();
  const codeInput = redeem.getByRole('textbox', { name: '积分兑换码' });
  await codeInput.fill('missing-code');
  await redeem.getByRole('button', { name: '立即兑换' }).click();
  await expect(redeem.getByRole('alert')).toHaveText('兑换码不存在，请核对订单中的内容');
  await expect(codeInput).toHaveValue('missing-code');
  await codeInput.fill(code);
  await redeem.getByRole('button', { name: '立即兑换' }).click();
  await expect(redeem.getByRole('status')).toHaveText('已兑换 50 积分。');
  await expect(codeInput).toHaveValue('');
  await expect(page.getByRole('region', { name: '余额变动' }).getByText('兑换码到账')).toBeVisible();
});

test('a previously assigned trial checkout can still be recovered', async ({ page }) => {
  const productUrl = 'https://wzyp.cn/item/assigned';
  const overview = { balance: 30, transactions: [], firstRechargeAvailable: true,
    firstTrialCheckoutAvailable: true, redeemRechargeEnabled: true,
    packages: [{ id: 'starter_50', label: 'Light', credits: 50, priceCny: 2.5 }] };
  let lookups = 0;
  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
  }, auth);
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api', '');
    switch (path) {
      case '/auth/refresh': return route.fulfill({ json: auth });
      case '/billing/me': return route.fulfill({ json: overview });
      case '/notifications': return route.fulfill({ json: [] });
      case '/notifications/stream': return route.fulfill({ contentType: 'text/event-stream', body: ': heartbeat\n\n' });
      case '/billing/first-trial/checkout':
        expect(route.request().method()).toBe('POST');
        lookups += 1;
        return route.fulfill({ json: { productUrl, purchasePass: 'test-pass', credits: 50, priceFen: 100 } });
      default: return route.fulfill({ json: {} });
    }
  });
  await page.goto('/#/credits');
  const previousCheckout = page.getByRole('button', { name: '查看已领取的首充名额' });
  await expect(previousCheckout).toBeEnabled();
  const checkout = page.getByRole('link', { name: '打开链动小铺', exact: true });
  await expect(checkout).toHaveCount(0);
  await previousCheckout.click();
  await expect(checkout).toHaveAttribute('href', productUrl);
  await expect(page.getByRole('textbox', { name: '首充购买口令' })).toHaveValue('test-pass');
  expect(lookups).toBe(1);
});

test('the super admin downloads a code batch as one card per line', async ({ page }) => {
  const adminAuth = { ...auth, user: { ...user, role: 'super_admin' } };
  const packages = [
    { id: 'first_trial_50', label: '首充体验', firstPurchaseOnly: true, credits: 50, priceCny: 1 },
    { id: 'starter_100', label: 'Standard', credits: 100, priceCny: 4 },
  ];
  const codes = [`DS-${'A'.repeat(32)}`, `DS-${'B'.repeat(32)}`];
  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
  }, adminAuth);
  await page.route('**/api/**', (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace('/api', '');
    switch (path) {
      case '/auth/refresh': return route.fulfill({ json: adminAuth });
      case '/billing/me': return route.fulfill({ json: { balance: 1000, packages, transactions: [] } });
      case '/admin/users':
      case '/admin/agent/runs':
      case '/admin/credit-transactions':
      case '/notifications': return route.fulfill({ json: [] });
      case '/admin/pricing': return route.fulfill({ json: {
        videoModels: {}, imageModels: {}, imageUpscale: {}, videoResolutionMultipliers: {}, multiframePer5Seconds: 15,
      } });
      case '/notifications/stream': return route.fulfill({ contentType: 'text/event-stream', body: ': heartbeat\n\n' });
      case '/admin/recharge-codes/batches':
        if (request.method() === 'GET') return route.fulfill({ json: [] });
        expect(request.postDataJSON()).toEqual({ packageId: 'starter_100', quantity: 2, credits: 100, priceCny: 4 });
        return route.fulfill({ status: 201, json: { id: 'batch-example', codes } });
      default: return route.fulfill({ json: {} });
    }
  });
  await page.goto('/#/admin');
  await page.getByRole('button', { name: /积分与充值/ }).first().click();
  await page.getByRole('tab', { name: '兑换码', exact: true }).click();
  await expect(page.getByRole('combobox', { name: '充值套餐' }).locator('option')).toHaveCount(1);
  await page.getByLabel('生成数量').fill('2');
  await page.getByRole('button', { name: '生成兑换码' }).click();
  await expect(page.getByRole('button', { name: '下载 TXT' })).toBeVisible();
  await page.getByRole('tab', { name: '积分流水' }).click();
  await page.getByRole('button', { name: '前往下载' }).click();
  const downloadEvent = page.waitForEvent('download');
  await page.getByRole('button', { name: '下载 TXT' }).click();
  const download = await downloadEvent;
  expect(download.suggestedFilename()).toBe('recharge-starter_100-batch-example.txt');
  expect(await readFile(await download.path(), 'utf-8')).toBe(`${codes.join('\n')}\n`);
});

test('workspace and long chat remain usable on phone with persisted state',async({page})=>{
  const state=await app(page,{chat:true});
  await page.setViewportSize({width:390,height:844});
  await page.goto('/#/create');
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toBeEnabled();
  await page.getByRole('textbox',{name:'文生视频提示词'}).fill('手机草稿');
  // Phones open AI 导演 from the bottom tab bar; the header toggle is hidden.
  const tabs=page.getByRole('navigation',{name:'主导航'});
  await expect(page.getByRole('button',{name:'打开 AI 导演',exact:true})).toBeHidden();
  await tabs.getByRole('button',{name:'AI 导演',exact:true}).click();
  await expect(tabs.getByRole('button',{name:'AI 导演',exact:true})).toHaveAttribute('aria-current','page');
  await expect(page.locator('.agent-message-list .agent-message')).toHaveCount(50);
  // Full width, ending above the tab bar.
  const panel=await page.locator('.studio-agent-panel').boundingBox();
  const bar=await tabs.boundingBox();
  expect(panel?.width).toBe(390);
  expect(Math.round((panel?.y||0)+(panel?.height||0))).toBeLessThanOrEqual(Math.round(bar?.y||0));
  await page.getByRole('button',{name:'查看更早消息',exact:true}).click();
  await expect(page.getByRole('button',{name:'返回最新消息',exact:true})).toBeVisible();
  // The full-width panel covers its backdrop; it closes from its own header.
  await page.locator('.studio-agent-panel').getByRole('button',{name:'收起 AI 导演',exact:true}).click();
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toHaveValue('手机草稿');
  await expect.poll(()=>page.locator('.studio-agent-panel').evaluate(node=>node.getBoundingClientRect().left)).toBeGreaterThanOrEqual(390);
  // 任务 shows progress and history instead of the composer; 创作 brings the draft back.
  await tabs.getByRole('button',{name:'任务'}).click();
  await expect(page.getByRole('heading',{name:'进行中'})).toBeVisible();
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toBeHidden();
  await tabs.getByRole('button',{name:'创作',exact:true}).click();
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toHaveValue('手机草稿');
  await expect(page.getByRole('heading',{name:'进行中'})).toHaveCount(0);
  await page.screenshot({path:'test-results/phase3-mobile.png',fullPage:true});
  expect(state.errors).toEqual([]);
});

test('the director explains the paid model requirements and restores it for eligible users', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await app(page, { chat: true });
  let enabled = false;
  let eligible = false;
  let savedModel = 'normal';
  const selections: string[] = [];
  await page.route('**/api/studio-agent/models', (route) => route.fulfill({
    json: { uncensoredEnabled: enabled, uncensoredEligible: eligible },
  }));
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', updatedAt: 1, modelChoice: savedModel, messages: [] },
  }));
  await page.route('**/api/studio-agent/conversations/conversation-test/activity', (route) => route.fulfill({
    json: { exists: true, updatedAt: 1, modelChoice: savedModel },
  }));
  await page.route('**/api/studio-agent/chat', (route) => {
    savedModel = route.request().postDataJSON().modelChoice;
    selections.push(savedModel);
    return route.fulfill({
      contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' }, body: 'data: [DONE]\n\n',
    });
  });

  const directorTab = page.getByRole('navigation', { name: '主导航' }).getByRole('button', { name: 'AI 导演', exact: true });
  const composer = page.locator('.agent-composer');
  const model = composer.getByRole('button', { name: /^导演模型/ });
  const models = composer.getByRole('listbox', { name: '选择导演模型' });
  const requirement = '由于成本原因，无审查模型的使用仅开放给plus充值档位及以上用户。';
  await page.goto('/#/create');
  await directorTab.click();
  await expect(model).toHaveText('正常');
  await model.click();
  await models.getByRole('option', { name: '无审查 未开放' }).click();
  await expect(model).toHaveText('正常');
  await expect(composer.getByText(`无审查模型暂未开放。${requirement}`, { exact: true })).toBeVisible();

  enabled = true;
  await page.reload();
  await directorTab.click();
  await model.click();
  await models.getByRole('option', { name: '无审查 需充值' }).click();
  await expect(model).toHaveText('正常');
  await expect(composer.getByText(requirement, { exact: true })).toBeVisible();
  expect(selections).toEqual([]);

  eligible = true;
  await page.reload();
  await directorTab.click();
  await model.click();
  await models.getByRole('option', { name: '无审查', exact: true }).click();
  await expect(model).toHaveText('无审查');
  await composer.getByRole('textbox', { name: '给 AI 导演发消息' }).fill('写一个咖啡广告的分镜');
  const send = composer.getByRole('button', { name: '发送', exact: true });
  expect((await send.boundingBox())!.x + (await send.boundingBox())!.width).toBeLessThanOrEqual(320);
  await send.click();
  await expect.poll(() => selections).toEqual(['uncensored']);
  await expect(composer.getByRole('textbox', { name: '给 AI 导演发消息' })).toHaveValue('');

  await page.reload();
  await directorTab.click();
  await expect(model).toHaveText('无审查');
});

test('the director choices keep clear of each other and open inside the screen', async ({ page }) => {
  await app(page, { chat: true });
  await page.route('**/api/studio-agent/models', (route) => route.fulfill({
    json: { uncensoredEnabled: true, uncensoredEligible: true },
  }));
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', updatedAt: 1, modelChoice: 'uncensored', messages: [] },
  }));
  const directorTab = page.getByRole('navigation', { name: '主导航' }).getByRole('button', { name: 'AI 导演', exact: true });
  const composer = page.locator('.agent-composer');
  const choices = composer.locator('.agent-composer-tools button[aria-haspopup="listbox"]');
  for (const [width, height] of [[320, 640], [390, 844], [1280, 800], [1920, 1000]]) {
    await page.setViewportSize({ width, height });
    await page.goto('/#/create');
    await page.reload();
    if (width < 721) await directorTab.click();
    await expect(choices).toHaveCount(4);
    await expect(choices.nth(0)).toHaveText('全托管');
    await expect(choices.nth(1)).toHaveText('无审查');
    const row = [composer.getByRole('button', { name: '上传参考素材' }), ...await choices.all(), composer.getByRole('button', { name: '发送' })];
    const boxes = await Promise.all(row.map(async (button) => (await button.boundingBox())!));
    for (let i = 1; i < boxes.length; i += 1) {
      expect(boxes[i].x, `${width}px, button ${i}`).toBeGreaterThanOrEqual(boxes[i - 1].x + boxes[i - 1].width);
    }
    for (const choice of await choices.all()) {
      // The value is shown in full, not cut to an ellipsis.
      expect(await choice.locator('strong').evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
      await choice.click();
      const menu = composer.getByRole('listbox');
      await expect(menu).toBeVisible();
      const box = (await menu.boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.y).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(width);
      expect(box.y + box.height).toBeLessThanOrEqual(height);
      await page.keyboard.press('Escape');
      await expect(menu).toHaveCount(0);
    }
  }
});

test('director waits for upload policy, preserves order across reload and sends both image IDs', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  let releasePolicy!: () => void;
  const delayed = new Promise<void>(resolve => { releasePolicy = resolve; });
  await page.route('**/api/agent/upload-policy', async route => {
    await delayed;
    await route.fulfill({ json: policy });
  });
  let upload = 0;
  await page.route('**/api/agent/uploads', route => route.fulfill({
    json: { id: 'ref-' + (++upload), mediaType: 'image' },
  }));
  await page.route('**/api/agent/uploads/*/thumb*', route => route.fulfill({ contentType: 'image/png', body: png }));
  const sent: string[][] = [];
  await page.route('**/api/studio-agent/chat', route => {
    sent.push(route.request().postDataJSON().messages[0].metadata?.referenceIds || []);
    return route.fulfill({
      contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' }, body: 'data: [DONE]\n\n',
    });
  });
  await page.goto('/#/create');
  const composer = page.locator('.agent-composer');
  const input = composer.getByLabel('给 AI 导演发消息');
  const files = composer.locator('input[type="file"]');
  const send = composer.getByRole('button', { name: '发送', exact: true });
  const renderer = await page.evaluate(() => {
    const gl = document.createElement('canvas').getContext('webgl');
    const ext = gl?.getExtension('WEBGL_debug_renderer_info');
    return gl && ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'unknown';
  });
  console.log('Director browser WebGL renderer', renderer);
  await input.fill('用这两张图做首尾帧');
  await files.setInputFiles({ name: 'first.png', mimeType: 'image/png', buffer: png });
  try {
    await input.press('Enter');
    await expect(composer.getByText('等待上传')).toBeVisible({ timeout: 2000 });
    await expect(send).toBeDisabled();
    expect(sent).toEqual([]);
  } finally {
    releasePolicy();
  }
  await expect(send).toBeEnabled();
  await page.reload();
  await expect(input).toHaveValue('用这两张图做首尾帧');
  await expect(composer.getByText('first.png')).toBeVisible();
  await files.setInputFiles({ name: 'last.png', mimeType: 'image/png', buffer: png });
  await expect(send).toBeEnabled();
  await send.click();
  await expect.poll(() => sent).toEqual([['ref-1', 'ref-2']]);
  await expect(composer.locator('.agent-reference-tile')).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('director never sends a partial batch after validation or upload failed', async ({ page }) => {
  const { requests, uploads } = await app(page, { chat: true });
  await page.goto('/#/create');
  const composer = page.locator('.agent-composer');
  const input = composer.getByLabel('给 AI 导演发消息');
  const send = composer.getByRole('button', { name: '发送', exact: true });
  await input.fill('用两张图一起生成');
  await composer.locator('input[type="file"]').setInputFiles([
    { name: 'good.png', mimeType: 'image/png', buffer: png },
    { name: 'empty.png', mimeType: 'image/png', buffer: Buffer.alloc(0) },
  ]);
  await expect(composer.getByText(/为空/)).toBeVisible();
  await expect(send).toBeDisabled();
  await input.press('Enter');
  await expect.poll(() => uploads.length).toBe(1);
  await page.reload();
  await expect(composer.getByText('empty.png', { exact: true })).toBeVisible();
  await expect(send).toBeDisabled();
  await composer.getByRole('button', { name: '移除 empty.png' }).click();
  await expect(send).toBeEnabled();
  expect(requests).not.toContain('/studio-agent/chat');
});

test('phone director retries a missing upload ID and retains all images after a failed chat', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  await page.setViewportSize({ width: 390, height: 844 });
  const uploadKeys: string[] = [];
  const sent: string[][] = [];
  await page.route('**/api/agent/uploads', route => {
    uploadKeys.push(route.request().headers()['idempotency-key']);
    return route.fulfill({ json: { id: uploadKeys.length === 1 ? '' : 'ref-mobile', mediaType: 'image' } });
  });
  await page.route('**/api/studio-agent/chat', route => {
    sent.push(route.request().postDataJSON().messages[0].metadata?.referenceIds || []);
    return route.fulfill({ status: 503, json: { detail: 'AI 导演暂不可用' } });
  });
  await page.goto('/#/create');
  await page.getByRole('navigation', { name: '主导航' }).getByRole('button', { name: 'AI 导演', exact: true }).click();
  const composer = page.locator('.agent-composer');
  const input = composer.getByLabel('给 AI 导演发消息');
  const send = composer.getByRole('button', { name: '发送', exact: true });
  await input.fill('按这张图做个分镜');
  await composer.locator('input[type=file]').setInputFiles({ name: '主角.png', mimeType: 'image/png', buffer: png });
  await expect(composer.getByRole('alert')).toContainText('未收到有效的素材信息');
  await expect(send).toBeDisabled();
  await input.press('Enter');
  expect(sent).toEqual([]);
  await composer.screenshot({ path: 'test-results/director-mobile-upload-error.png' });
  await composer.getByRole('button', { name: '重试', exact: true }).click();
  await expect(send).toBeEnabled();
  await expect(composer.getByRole('alert')).toHaveCount(0);
  expect(uploadKeys).toEqual([uploadKeys[0], uploadKeys[0]]);
  await send.click();
  await expect(page.locator('.agent-error')).toContainText('AI 导演暂不可用');
  await expect(composer.getByRole('button', { name: '移除 主角.png' })).toBeVisible();
  await expect(input).toHaveValue('按这张图做个分镜');
  expect(sent).toEqual([['ref-mobile']]);
  expect(errors).toEqual([]);
});

test('director preserves selection order when uploads finish out of order and deduplicates identical IDs', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  let finishFirst!: () => void;
  const first = new Promise<void>(resolve => { finishFirst = resolve; });
  const completed: string[] = [];
  await page.route('**/api/agent/uploads', async route => {
    const name = route.request().postDataBuffer()?.toString('latin1').match(/filename="(\w+)\.png"/)?.[1];
    if (name === 'first') await first;
    await route.fulfill({ json: { id: name === 'first' ? 'ref-first' : 'ref-last', mediaType: 'image' } });
    completed.push(name || '');
  });
  await page.route('**/api/studio-agent/chat', route => route.fulfill({
    contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' }, body: 'data: [DONE]\n\n',
  }));
  await page.goto('/#/create');
  const composer = page.locator('.agent-composer');
  const send = composer.getByRole('button', { name: '发送', exact: true });
  await composer.getByLabel('给 AI 导演发消息').fill('按顺序用作首尾帧');
  await composer.locator('input[type=file]').setInputFiles(['first', 'last', 'copy'].map(name => ({
    name: name + '.png', mimeType: 'image/png', buffer: png,
  })));
  try {
    await expect.poll(() => completed).toEqual(['last', 'copy']);
    await expect(send).toBeDisabled();
  } finally {
    finishFirst();
  }
  await expect(composer.getByText('重复素材只发送一次。')).toBeVisible();
  const sent = page.waitForRequest('**/api/studio-agent/chat');
  await send.click();
  const message = (await sent).postDataJSON().messages[0];
  expect(message.metadata.referenceIds).toEqual(['ref-first', 'ref-last']);
  expect(message.metadata.references.map((ref: { id: string }) => ref.id)).toEqual(message.metadata.referenceIds);
  expect(errors).toEqual([]);
});

test('failed director submissions keep the draft without accumulating duplicate messages', async ({ page }) => {
  await app(page, { chat: true });
  await page.route('**/api/studio-agent/chat', route => route.fulfill({ status: 503, json: { detail: 'AI 导演暂不可用' } }));
  await page.goto('/#/create');
  const composer = page.locator('.agent-composer');
  const input = composer.getByLabel('给 AI 导演发消息');
  await input.fill('暂时无法发送的消息');
  await expect(composer).toContainText('全托管可自动生成并扣积分');
  for (let attempt = 0; attempt < 2; attempt++) {
    await composer.getByRole('button', { name: '发送', exact: true }).click();
    await expect(page.locator('.agent-error')).toContainText('AI 导演暂不可用');
    await expect(input).toHaveValue('暂时无法发送的消息');
    await expect(page.locator('.agent-message.user').filter({ hasText: '暂时无法发送的消息' })).toHaveCount(0);
  }
});

test('director shows the full-auto charge and prompt adjustment risk inside the mode menu', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, route => route.fulfill({
    json: { id: 'conversation-test', updatedAt: 1, executionMode: 'auto', messages: [] },
  }));
  await page.goto('/#/create');
  const renderer = await page.evaluate(() => {
    const gl = document.createElement('canvas').getContext('webgl');
    const ext = gl?.getExtension('WEBGL_debug_renderer_info');
    return gl && ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'unknown';
  });
  console.log('Director risk WebGL renderer', renderer);
  const composer = page.locator('.agent-composer');
  const mode = composer.getByRole('button', { name: /^执行模式/ });
  await expect(mode).toHaveAccessibleDescription(/不限次数.*消耗积分/);
  await mode.click();
  const menu = composer.getByRole('listbox', { name: '选择执行模式' });
  const auto = composer.getByRole('option', { name: '全托管', exact: true });
  const risk = menu.locator('.single-dropdown-risk');
  await expect(risk).toContainText('重拍和重试不限次数，每次可能消耗积分，已出片仍计费');
  await expect(risk).toContainText('缺参考图即暂停，绝不用文字或重绘图替代');
  await expect(auto).toHaveAccessibleDescription(/积分.*剧本/);
  // The notice is part of the menu: nothing floats over the options or the message box.
  for (const target of [auto, composer.getByRole('option', { name: '确认', exact: true })]) {
    await target.hover();
    await expect(page.getByRole('tooltip')).toHaveCount(0);
    await expect(risk).toBeInViewport({ ratio: 1 });
  }
  const [riskBox, optionBox] = [(await risk.boundingBox())!, (await menu.getByRole('option').last().boundingBox())!];
  expect(riskBox.y).toBeGreaterThanOrEqual(optionBox.y + optionBox.height);
  await page.screenshot({ path: 'test-results/director-retry-risk.png' });
  await page.keyboard.press('Escape');
  await expect(composer.getByRole('listbox')).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('the director keeps polling a paused plan until the retry-limit follow-up reaches the card', async ({ page }) => {
  await app(page, { chat: true });
  const shot = { index: 0, mediaType: 'video', title: '茶馆', prompt: '杯口的蒸汽', state: 'failed',
    attempt: 31, credits: 10, run: { id: 'failed-31', status: 'failed', error: '即梦反馈：第1张参考图中茶杯的图案涉及版权。' } };
  const plan = { kind: 'generation_plan', actionId: 'limit-plan', title: '午后茶馆', status: 'partial',
    updatedAt: 1, autoFollow: true, autoExecute: true, awaitingRetryFollowup: true, shots: [shot] };
  let submitted = false;
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, route => route.fulfill({
    json: { id: 'conversation-test', updatedAt: 1, latestPlan: plan, messages: [] },
  }));
  await page.route('**/api/studio-agent/actions/limit-plan', route => route.fulfill({
    json: submitted ? { ...plan, updatedAt: 2, status: 'running', awaitingRetryFollowup: false,
      shots: [{ ...shot, attempt: 32, state: 'generating', tuningNote: '保持相邻帧的纹理与光影过渡连贯。',
        history: [{ attempt: 31, outcome: 'failed', error: shot.run.error }],
        run: { id: 'new-run', status: 'generating' } }] } : plan,
  }));
  await page.goto('/#/create');
  const card = page.getByRole('region', { name: '方案详情' });
  await expect(card.getByText(/原样重试已达 30 次上限/)).toBeVisible();
  await expect(card.getByRole('button', { name: '继续生成' })).toHaveCount(0);
  await expect(card.getByRole('button', { name: '停止自动重试' })).toBeVisible();
  await card.getByRole('button', { name: /镜头详情.*茶馆/ }).click();
  await expect(card.locator('.plan-shot-failure')).toContainText(shot.run.error);
  await card.getByRole('button', { name: /收起详情.*茶馆/ }).click();
  submitted = true;
  await expect(card.getByRole('button', { name: /镜头详情.*茶馆.*生成中/ })).toBeVisible({ timeout: 10000 });
  await card.getByRole('button', { name: /镜头详情.*茶馆/ }).click();
  await expect(card.getByText(/微调内容.*光影/)).toBeVisible({ timeout: 10000 });
  await expect(card.locator('.plan-shot-failure')).toContainText('第 31 次失败原因');
  await expect(card.locator('.plan-shot-failure')).toContainText(shot.run.error);
});

test('the director blocks a second charge and refreshes a paused card when the refund settles', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  const shot = { index: 0, mediaType: 'video', title: '海边', state: 'failed', credits: 10,
    run: { id: 'shore-1', status: 'failed', error: '生成超时' } };
  const plan = { kind: 'generation_plan', actionId: 'refund-plan', status: 'partial', updatedAt: 1,
    title: '沿海公路', remainingCredits: 10, creditBalance: 490, autoFollow: false,
    pauseReason: '积分退款尚未完成', shots: [{ ...shot, refundPending: true }] };
  let settled = false;
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, route => route.fulfill({
    json: { id: 'conversation-test', latestPlan: plan, messages: [] },
  }));
  await page.route('**/api/studio-agent/actions/refund-plan', route => route.fulfill({
    json: settled ? { ...plan, creditBalance: 500, updatedAt: 2, pauseReason: '原任务已退款，重新生成需要再次扣费',
      shots: [{ ...shot, refundPending: false }] } : plan,
  }));
  await page.goto('/#/create');
  const card = page.getByRole('region', { name: '方案详情' });
  const resume = card.getByRole('button', { name: '继续生成' });
  await expect(card.getByText(/积分退款尚未完成/)).toBeVisible();
  await expect(resume).toBeDisabled();
  settled = true;
  await expect(resume).toBeEnabled({ timeout: 10000 });
  await expect(card.getByText(/原任务已退款/)).toBeVisible();
  expect(errors).toEqual([]);
});

test('the director can recover a deleted selection from another take without paying again', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  const shot = { index: 0, mediaType: 'video', title: '海边', state: 'cancelled', credits: 10, reselectTake: true,
    takes: [{ id: 'shore-1', kind: 'video', status: 'completed', url: '/shore-1.webm' }] };
  const plan = { kind: 'generation_plan', actionId: 'choose-plan', status: 'partial', updatedAt: 3, shots: [shot],
    title: '沿海公路', remainingCredits: 0, autoFollow: true, pauseReason: '选定的视频版本已删除，请重新选择' };
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, route => route.fulfill({
    json: { id: 'conversation-test', latestPlan: plan, messages: [] },
  }));
  await page.route('**/api/studio-agent/actions/choose-plan', route => route.fulfill({ json: plan }));
  await page.route('**/shore-1.webm', route => route.fulfill({ contentType: 'video/webm', body: previewClip }));
  await page.goto('/#/create');
  const card = page.getByRole('region', { name: '方案详情' });
  await expect(card.getByText(/选定的视频版本已删除/)).toBeVisible();
  await expect(card.getByRole('button', { name: '继续生成' })).toBeDisabled();
  await card.getByRole('button', { name: /镜头详情.*海边/ }).click();
  await card.getByRole('button', { name: /比较版本/ }).click();
  await expect(card.getByRole('button', { name: '采用此版本' })).toBeEnabled();
  expect(errors).toEqual([]);
});

for (const recovery of ['activity', 'reload', 'choice']) {
  test('director keeps confirmation and turn identity after 409 and changed ' + recovery, async ({ page }) => {
    const { errors, uploads } = await app(page, { chat: true });
    let changed = false;
    const options = () => changed
      ? { executionMode: 'auto', videoMode: 'frames2video', modelChoice: 'uncensored' }
      : { executionMode: 'confirm', videoMode: 'preset', modelChoice: 'normal' };
    const messages = recovery === 'choice' ? [{ id: 'q', role: 'assistant', parts: [{
      type: 'tool-ask_clarification', toolCallId: 'q', state: 'output-available',
      output: { question: '想做什么？', options: [{ label: '竖屏广告' }, { label: '剧情短片' }] },
    }] }] : [];
    await page.route('**/api/studio-agent/models', route => route.fulfill({
      json: { uncensoredEnabled: true, uncensoredEligible: true },
    }));
    const sent: { id: string; messageId: string; executionMode: string }[] = [];
    await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, route => route.fulfill({
      json: { id: 'conversation-test', updatedAt: 1, ...options(), messages },
    }));
    await page.route('**/api/studio-agent/conversations/conversation-test/activity', route => route.fulfill({
      json: { exists: true, updatedAt: 1, ...options() },
    }));
    await page.route('**/api/studio-agent/chat', route => {
      sent.push(route.request().postDataJSON());
      return route.fulfill({ status: 409, json: { detail: '上一条消息还在回复中，请稍候' } });
    });
    const activity = () => page.waitForResponse('**/api/studio-agent/conversations/conversation-test/activity');
    const opened = activity();
    await page.goto('/#/create');
    await (await opened).finished();
    const composer = page.locator('.agent-composer');
    const mode = composer.getByRole('button', { name: /^执行模式/ });
    const send = composer.getByRole('button', { name: '发送', exact: true });
    const input = composer.getByLabel('给 AI 导演发消息');
    await expect(mode).toHaveText('确认');
    await mode.click();
    await composer.getByRole('option', { name: '全托管', exact: true }).click();
    await mode.click();
    await composer.getByRole('option', { name: /确认/ }).click();
    const submit = recovery === 'choice' ? composer.getByRole('button', { name: /竖屏广告/ }) : send;
    if (recovery !== 'choice') {
      await input.fill('生成这张图前先确认费用');
      await composer.locator('input[type=file]').setInputFiles({ name: 'reference.png', mimeType: 'image/png', buffer: png });
    }
    if (recovery === 'activity') changed = true;
    const afterConflict = activity();
    await submit.click();
    await expect(page.locator('.agent-error')).toContainText('上一条消息还在回复中');
    await (await afterConflict).finished();
    if (recovery !== 'activity') {
      changed = true;
      await page.reload();
    }
    await expect(input).toHaveValue(recovery === 'choice' ? '' : '生成这张图前先确认费用');
    await submit.click();
    await expect.poll(() => sent.length).toBe(2);
    expect(uploads).toHaveLength(recovery === 'choice' ? 0 : 1);
    expect(sent[0]).toMatchObject({ executionMode: 'confirm', videoMode: 'preset', modelChoice: 'normal' });
    expect(sent[1]).toEqual(sent[0]);
    await expect(mode).toHaveText('确认');
    expect(errors).toEqual([]);
  });
}

test('the director composer defaults to 全托管 execution mode and sends executionMode changes', async ({ page }) => {
  await app(page, { chat: true });
  let savedExecutionMode: string | null = null;
  const sentModes: string[] = [];
  const qualityPolicies: (string | undefined)[] = [];
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', updatedAt: 1, executionMode: savedExecutionMode, messages: [] },
  }));
  await page.route('**/api/studio-agent/conversations/conversation-test/activity', (route) => route.fulfill({
    json: { exists: true, updatedAt: 1, executionMode: savedExecutionMode },
  }));
  await page.route('**/api/studio-agent/chat', (route) => {
    savedExecutionMode = route.request().postDataJSON().executionMode;
    qualityPolicies.push(route.request().postDataJSON().qualityPolicy);
    sentModes.push(savedExecutionMode ?? '');
    return route.fulfill({
      contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' }, body: 'data: [DONE]\n\n',
    });
  });

  await page.goto('/#/create');
  const composer = page.locator('.agent-composer');
  const mode = composer.getByRole('button', { name: /^执行模式/ });
  const input = composer.getByRole('textbox', { name: '给 AI 导演发消息' });
  const send = composer.getByRole('button', { name: '发送', exact: true });
  await expect(mode).toHaveText('全托管');

  await input.fill('直接帮我生成一支咖啡宣传片');
  await send.click();
  await expect.poll(() => sentModes).toEqual(['auto']);

  await mode.click();
  await composer.getByRole('option', { name: /确认/ }).click();
  await expect(mode).toHaveText('确认');
  await input.fill('下一条先让我确认');
  await send.click();
  await expect.poll(() => sentModes).toEqual(['auto', 'confirm']);
  expect(qualityPolicies).toEqual(['director-v1', undefined]);

  await page.reload();
  await expect(mode).toHaveText('确认');
});

test('the director composer remembers the chosen video mode and sends it with the next message', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await app(page, { chat: true });
  let savedMode = 'preset';
  const modes: string[] = [];
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', updatedAt: 1, videoMode: savedMode, messages: [] },
  }));
  await page.route('**/api/studio-agent/conversations/conversation-test/activity', (route) => route.fulfill({
    json: { exists: true, updatedAt: 1, videoMode: savedMode },
  }));
  await page.route('**/api/studio-agent/chat', (route) => {
    savedMode = route.request().postDataJSON().videoMode;
    modes.push(savedMode);
    return route.fulfill({
      contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' }, body: 'data: [DONE]\n\n',
    });
  });

  const directorTab = page.getByRole('navigation', { name: '主导航' }).getByRole('button', { name: 'AI 导演', exact: true });
  await page.goto('/#/create');
  await directorTab.click();
  const composer = page.locator('.agent-composer');
  const mode = composer.getByRole('button', { name: /^分镜生成方式/ });
  const input = composer.getByRole('textbox', { name: '给 AI 导演发消息' });
  const send = composer.getByRole('button', { name: '发送', exact: true });
  await expect(mode).toHaveText('跟随预设');
  await page.getByRole('button', { name: '用参考图做首尾帧' }).click();
  await expect(input).toBeFocused();
  await expect(input).toHaveValue(/首帧和尾帧/);
  expect(modes).toEqual([]);
  await page.reload();
  await directorTab.click();
  await expect(mode).toHaveText('首尾帧');
  await expect(input).toHaveAttribute('placeholder', /缺少的画面由导演准备/);
  await input.fill('拍一支咖啡广告');
  await send.click();
  await expect.poll(() => modes).toEqual(['frames2video']);
  await expect(input).toHaveValue('');
  await expect.poll(() => page.evaluate(() =>
    localStorage.getItem('dreamina_director_draft:browser-user:conversation-test'))).toBeNull();
  await page.reload();
  await directorTab.click();
  await expect(mode).toHaveText('首尾帧');
  await mode.press('ArrowDown');
  const modesMenu = composer.getByRole('listbox', { name: '选择分镜生成方式' });
  const preset = modesMenu.getByRole('option', { name: '跟随预设' });
  await expect(preset).toBeFocused();
  await preset.press('Enter');
  await expect(mode).toHaveText('跟随预设');
  await expect(mode).toBeFocused();
  const reasoning = composer.getByRole('button', { name: /^思考强度/ });
  await reasoning.click();
  const reasoningMenu = composer.getByRole('listbox', { name: '选择思考强度' });
  const lastLevel = reasoningMenu.getByRole('option', { name: '深入' });
  await expect(reasoningMenu.getByRole('option', { selected: true })).toBeFocused();
  await page.keyboard.press('End');
  await expect(lastLevel).toBeFocused();
  await lastLevel.press('Escape');
  await expect(reasoning).toBeFocused();
  await expect(reasoningMenu).toBeHidden();
  await input.fill('做一个新的方案');
  await send.click();
  await expect.poll(() => modes).toEqual(['frames2video', 'preset']);
});

test('the director card waits for a separate video approval after attaching generated frames', async ({ page }) => {
  const state = await app(page, { chat: true });
  const image = {
    index: 0, title: '咖啡馆背景', mediaType: 'image', taskLabel: '文生图',
    prompt: '晨光中的咖啡馆', credits: 12, status: 'waiting', state: 'waiting',
  };
  const imageRun = { id: 'image-run', status: 'generating' };
  const tail = { id: 'generated-cafe', name: '咖啡馆背景.png', mediaType: 'image' };
  const video = {
    index: 1, title: '开场', mediaType: 'video', taskType: 'frames2video', taskLabel: '首尾帧',
    prompt: '镜头从咖啡杯推向窗边', credits: 50, status: 'waiting', state: 'waiting',
    references: [{ id: 'uploaded-cup', name: '咖啡杯.png', mediaType: 'image' }, tail],
  };
  const pending = {
    kind: 'generation_plan', actionId: 'act-reference-test', status: 'pending', phase: 'references',
    title: '咖啡馆广告', shots: [image], videoShotCount: 1, remainingCredits: 12, creditBalance: 10000, updatedAt: 1,
    videoShots: [{ ...video, references: [video.references[0], { ...tail, pending: true }] }],
    videoDuration: 5, videoCredits: 50, projectCredits: 62,
  };
  const ready = {
    ...pending, phase: 'video', updatedAt: 3, remainingCredits: 50, shots: [video],
    referenceShots: [{ ...image, state: 'succeeded', run: { ...imageRun, status: 'completed' } }],
  };
  let current = pending;
  const approvals: string[] = [];
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: {
      id: 'conversation-test', updatedAt: 1, before: null, totalMessages: 1,
      messages: [{
        id: 'assistant-plan', role: 'assistant', parts: [{
          type: 'tool-propose_production_plan', toolCallId: 'plan-tool', state: 'output-available', output: pending,
        }],
      }],
    },
  }));
  await page.route('**/api/studio-agent/actions/act-reference-test', (route) => route.fulfill({ json: current }));
  await page.route('**/api/studio-agent/actions/act-reference-test/approve', (route) => {
    const { phase } = route.request().postDataJSON();
    approvals.push(phase);
    current = phase === 'references'
      ? { ...pending, status: 'running', updatedAt: 2, shots: [{ ...image, run: imageRun }] }
      : { ...ready, status: 'running', updatedAt: 4 };
    return route.fulfill({ json: current });
  });
  await page.route('**/api/agent/uploads/generated-cafe', (route) => route.fulfill({ contentType: 'image/png', body: png }));
  await page.route('**/api/agent/uploads/uploaded-cup', (route) => route.fulfill({ contentType: 'image/png', body: png }));

  await page.goto('/#/create');
  await page.getByRole('button', { name: /镜头详情.*开场/ }).click();
  await expect(page.getByText('尾帧待生成 · 咖啡馆背景.png', { exact: true })).toBeVisible();
  await expect(page.getByText(/参考图 2 张（1 张待生成）/)).toBeVisible();
  await page.getByRole('button', { name: '确认生图（12 积分）' }).click();
  await expect.poll(() => approvals).toEqual(['references']);
  await expect(page.getByRole('button', { name: '确认生成视频（50 积分）' })).toHaveCount(0);
  current = ready;
  const approveVideo = page.getByRole('button', { name: '确认生成视频（50 积分）' });
  await expect(approveVideo).toBeVisible({ timeout: 10000 });
  await expect(page.locator('.agent-plan-references img')).toHaveCount(2);
  await expect(page.locator('.agent-plan-references small')).toHaveText(['首帧', '尾帧']);
  expect(approvals).toEqual(['references']);
  await approveVideo.click();
  await expect.poll(() => approvals).toEqual(['references', 'video']);
  expect(state.errors).toEqual([]);
});

test('the director has a conversation stop control while following up', async ({ page }) => {
  const state = await app(page, { chat: true });
  let following = true;
  const path = '**/api/studio-agent/conversations/conversation-test';
  await page.route(path + '/activity', (route) => route.fulfill({
    json: { exists: true, updatedAt: 1, following, directorWorking: following, uiMessageCount: 260 },
  }));
  await page.route(path + '/stop-retries', (route) => {
    expect(route.request().method()).toBe('POST');
    following = false;
    return route.fulfill({ json: { stoppedPlans: 1, message: '已停止当前对话中 1 个方案的自动重试。' } });
  });

  await page.goto('/#/create');
  await expect(page.getByText('AI 导演正在根据生成结果处理…')).toBeVisible();
  await page.getByRole('textbox', { name: '给 AI 导演发消息' }).fill('停止重试');
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeEnabled();
  await page.getByRole('button', { name: '停止本对话重试' }).click();
  await expect(page.getByText('已停止当前对话中 1 个方案的自动重试。')).toBeVisible();
  await expect(page.getByRole('button', { name: '停止本对话重试' })).toHaveCount(0);
  expect(state.errors).toEqual([]);
});

test('asset tiles use small thumbnails while image preview retains original dimensions',async({page})=>{
  const state=await app(page);
  await page.goto('/#/create');
  const image=await page.evaluate(()=>{
    const canvas=document.createElement('canvas');canvas.width=1000;canvas.height=500;
    const ctx=canvas.getContext('2d')!;ctx.fillStyle='#346abf';ctx.fillRect(0,0,1000,500);
    return canvas.toDataURL('image/png').split(',')[1];
  });
  await page.route('**/api/agent/assets',route=>route.fulfill({contentType:'application/json',body:JSON.stringify([{id:'large-asset',name:'large.png',size:10000,mediaType:'image',createdAt:1}])}));
  await page.route('**/api/agent/uploads/large-asset',route=>route.fulfill({contentType:'image/png',body:Buffer.from(image,'base64')}));
  await page.reload();
  await page.getByRole('button',{name:'打开资产库',exact:true}).click();
  const thumbnail=page.locator('.asset-tile-thumb img');
  await expect.poll(()=>thumbnail.evaluate((node:HTMLImageElement)=>node.naturalWidth)).toBe(320);
  await page.getByRole('button',{name:'查看 large.png 全图',exact:true}).click();
  const original=page.getByRole('dialog',{name:'large.png'}).getByRole('img',{name:'large.png'});
  await expect.poll(()=>original.evaluate((node:HTMLImageElement)=>node.naturalWidth)).toBe(1000);
  await page.getByRole('button',{name:'关闭图片预览',exact:true}).click();
  expect(state.errors).toEqual([]);
});

test('closed asset library skips prefetching, token refresh avoids double fetches, and open tiles use signed thumbUrl directly', async ({ page }) => {
  const state = await app(page);
  let refreshCount = 0;
  const assetListAuthHeaders: string[] = [];
  let thumbRequests = 0;
  let originalRequests = 0;
  const thumbUrl = '/api/thumbs/_assets/fast-asset?expires=9999999999&signature=test';

  await page.route('**/api/auth/refresh', (route) => {
    refreshCount += 1;
    const rotated = `${Buffer.from(JSON.stringify({ email: user.email, nonce: `rotated-${refreshCount}` })).toString('base64url')}.sig-${refreshCount}`;
    return route.fulfill({ json: { token: rotated, user } });
  });
  await page.route('**/api/agent/assets', (route) => {
    assetListAuthHeaders.push(route.request().headers().authorization || '');
    return route.fulfill({
      json: [{ id: 'fast-asset', name: '角色立绘.png', size: 4_000_000, mediaType: 'image', createdAt: 1, category: 'character', thumbUrl }],
    });
  });
  await page.route('**/api/thumbs/_assets/fast-asset**', (route) => {
    thumbRequests += 1;
    return route.fulfill({ contentType: 'image/png', body: png });
  });
  await page.route('**/api/agent/uploads/fast-asset**', (route) => {
    originalRequests += 1;
    return route.fulfill({ contentType: 'image/png', body: png });
  });

  await page.goto('/#/create');
  await expect(page.getByRole('button', { name: '打开资产库', exact: true })).toBeVisible();
  await expect.poll(() => refreshCount).toBeGreaterThanOrEqual(1);
  await expect.poll(() => assetListAuthHeaders.length).toBeGreaterThanOrEqual(1);
  await page.waitForTimeout(150);

  // Panel is closed: zero thumbnail or original downloads.
  expect(thumbRequests).toBe(0);
  expect(originalRequests).toBe(0);

  // Rotate the session token while closed: /agent/assets must NOT be re-fetched.
  const listCountAfterMount = assetListAuthHeaders.length;
  const refreshAfterMount = refreshCount;
  await page.evaluate(() => window.dispatchEvent(new Event('online')));
  await expect.poll(() => refreshCount).toBeGreaterThan(refreshAfterMount);
  await page.waitForTimeout(200);
  expect(assetListAuthHeaders.length).toBe(listCountAfterMount);
  expect(thumbRequests).toBe(0);
  expect(originalRequests).toBe(0);

  // Opening the library loads the signed thumbnail directly without touching /agent/uploads/{id}.
  await page.getByRole('button', { name: '打开资产库', exact: true }).click();
  const tileImg = page.locator('.asset-tile-thumb img');
  await expect(tileImg).toHaveAttribute('src', thumbUrl);
  await expect.poll(() => thumbRequests).toBe(1);
  expect(originalRequests).toBe(0);

  // Trigger another session token refresh while open: neither asset list nor thumbnails re-fetch.
  const refreshBeforeOnline = refreshCount;
  await page.evaluate(() => window.dispatchEvent(new Event('online')));
  await expect.poll(() => refreshCount).toBeGreaterThan(refreshBeforeOnline);
  await page.waitForTimeout(200);
  expect(assetListAuthHeaders.length).toBe(listCountAfterMount);
  expect(thumbRequests).toBe(1);
  expect(originalRequests).toBe(0);

  // Adding the asset to composer also reuses the thumbnail without downloading the original.
  await page.getByRole('tab', { name: '图生视频', exact: true }).click();
  await page.getByRole('button', { name: '将 角色立绘.png 用作创作台参考图' }).click();
  expect(originalRequests).toBe(0);

  // Opening full-screen preview fetches the original image on demand.
  await page.getByRole('button', { name: '查看 角色立绘.png 全图', exact: true }).click();
  await expect.poll(() => originalRequests).toBe(1);
  await page.getByRole('button', { name: '关闭图片预览', exact: true }).click();
  expect(state.errors).toEqual([]);
});

test('explicit session expiration signs out while keeping the saved draft for reauthentication',async({page})=>{
  await app(page);
  await page.goto('/#/create');
  await expect(page.getByRole('textbox',{name:'文生视频提示词'})).toBeEnabled();
  await page.getByRole('textbox',{name:'文生视频提示词'}).fill('重新登录后继续');
  await page.waitForTimeout(500);
  await page.route('**/api/auth/refresh',route=>route.fulfill({status:401,contentType:'application/json',body:JSON.stringify({detail:'expired'})}));
  await page.reload();
  await expect(page).toHaveURL(/#\/login$/);
  expect(await page.evaluate(()=>localStorage.getItem('dreamina_studio_session_auth'))).toBeNull();
  expect(await page.evaluate(()=>JSON.parse(localStorage.getItem('dreamina-draft-v1:browser-user')||'null')?.draft.idea)).toBe('重新登录后继续');
});

const accountSettings = {
  creationDefaults: { taskType: 'text2video', model: null, ratio: '16:9', resolution: '720p', duration: 5, folderKey: 'folder:unfiled' },
  notifications: { taskCompleted: true, taskFailed: true, recharge: true, lowBalance: true },
  lowBalanceThreshold: 100,
};

async function mockAccount(page: Page, settings = accountSettings, ...otherPages: Page[]) {
  const calls: { path: string; body: unknown }[] = [];
  let current = structuredClone(settings);
  const handle = async (route: Route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace('/api', '');
    const reply = (body: unknown) => route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) });
    if (path === '/auth/me/settings' && request.method() === 'PATCH') {
      const body = request.postDataJSON();
      calls.push({ path, body });
      current = {
        ...current, ...body,
        ...('supportsNotificationPatch' in current && current.supportsNotificationPatch === true && body.notifications
          ? { notifications: { ...current.notifications, ...body.notifications } } : {}),
      };
      return reply(current);
    }
    if (path === '/auth/me/settings') return reply(current);
    if (path === '/auth/me/mfa') return reply({ enabled: false, requiredForRole: false });
    if (path === '/auth/me/usage') return reply({
      monthStart: 1793462400,
      month: { videos: 12, images: 30, creditsSpent: 860 },
      total: { videos: 48, images: 120, creditsSpent: 4200 },
      storage: { libraryBytes: 36 * 1048576, libraryCount: 48, libraryLimitBytes: 200 * 1048576, libraryLimitCount: 200 },
    });
    if (path === '/auth/me/logins') return reply([
      { id: 'l1', method: 'password', ip: '203.0.113.8', createdAt: 1794000000,
        userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0 Safari/537.36 Edg/130.0' },
      { id: 'l2', method: 'password', ip: '198.51.100.4', createdAt: 1793900000,
        userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Version/18.0 Mobile/15E148 Safari/604.1' },
    ]);
    return route.fallback();
  };
  for (const client of [page, ...otherPages]) await client.route('**/api/auth/me/**', handle);
  return calls;
}

test('the site theme persists across routes and styles dialogs mounted outside the page', async ({ page }) => {
  const { errors } = await app(page);
  await mockAccount(page);

  const root = page.locator('html');
  const toggle = page.getByRole('button', { name: '深色模式' });
  await page.goto('/#/create');
  await expect(toggle).toHaveAttribute('aria-pressed', 'false');
  await toggle.click();
  await expect(root).toHaveAttribute('data-theme', 'dark');
  await expect(page.locator('.single-composer')).toHaveCSS('background-color', 'rgb(34, 34, 32)');

  await page.getByRole('button', { name: '通知', exact: true }).click();
  await expect(page.locator('.notification-panel')).toHaveCSS('background-color', 'rgb(34, 34, 32)');
  await page.goto('/#/profile');
  await page.reload();
  await expect(toggle).toHaveAttribute('aria-pressed', 'true');
  await expect(root).toHaveCSS('color-scheme', 'dark');

  await page.goto('/#/credits');
  await page.getByRole('button', { name: '联系客服', exact: true }).click();
  const contact = page.getByRole('dialog', { name: '添加 QQ 技术服务群' });
  await expect(contact.locator('.contact-modal')).toHaveCSS('background-color', 'rgb(34, 34, 32)');
  await expect(contact.getByRole('button', { name: '关闭联系方式' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(contact).toHaveCount(0);
  await expect(page.getByRole('button', { name: '联系客服', exact: true })).toBeFocused();

  await page.goto('/#/register');
  // Pages switch once their code has loaded; wait for the sign-up form itself.
  await expect(page.getByRole('heading', { name: '开启你的创作之旅' })).toBeVisible();
  await expect(toggle).toHaveAttribute('aria-pressed', 'true');
  await toggle.press('Space');
  await expect(root).toHaveAttribute('data-theme', 'light');
  await page.goto('/#/create');
  await expect(page.locator('.single-composer')).toHaveCSS('background-color', 'rgb(255, 255, 255)');

  await page.setViewportSize({ width: 320, height: 690 });
  await page.locator('.workspace-account-trigger').click();
  const compactToggle = page.getByRole('menuitemcheckbox', { name: '深色模式' });
  await compactToggle.click();
  await expect(compactToggle).toHaveAttribute('aria-checked', 'true');
  await expect(root).toHaveAttribute('data-theme', 'dark');
  expect(errors).toEqual([]);
});

test('resuming a suspended tab reconciles a missed sign-out before a late refresh', async ({ page }) => {
  await app(page);
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/auth/refresh', async route => {
    await gate;
    await route.fulfill({ json: auth });
  });
  const pending = page.waitForRequest('**/api/auth/refresh');
  await page.goto('/#/create');
  await pending;
  try {
    await expect(page.locator('.single-composer textarea').first()).toBeVisible();
    await page.evaluate(() => {
      // A background page may have missed the storage event while suspended.
      localStorage.removeItem('dreamina_studio_session_auth');
      window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }));
    });
    await expect(page).toHaveURL(/#\/login$/);
  } finally {
    release();
  }
  await expect(page.getByRole('button', { name: /登录/ }).first()).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem('dreamina_studio_session_auth'))).toBeNull();
});

for (const [refreshStatus, passwordStatus] of [[200, 200], [401, 200], [401, 409]] as const) {
  test(`password rotation (${passwordStatus}) settles after a concurrent ${refreshStatus} refresh of the previous token`, async ({ page }) => {
    await app(page);
    await mockAccount(page);
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route('**/api/auth/me', async route => {
      await gate;
      await route.fulfill({
        status: passwordStatus,
        json: passwordStatus === 200 ? { token: 'password-token', user } : { detail: 'session changed' },
      });
    });
    const initial = page.waitForResponse('**/api/auth/refresh');
    await page.goto('/#/profile');
    await (await initial).finished();
    await page.route('**/api/auth/refresh', route => route.fulfill({
      status: refreshStatus,
      json: refreshStatus === 200 ? { ...auth, token: 'old-refresh' } : { detail: 'revoked' },
    }));
    const password = page.locator('#profile-password');
    await password.getByLabel('当前密码').fill('old-password');
    await password.getByLabel('新密码', { exact: true }).fill('new-password-1');
    await password.getByLabel('确认新密码').fill('new-password-1');
    const started = page.waitForRequest('**/api/auth/me');
    const completed = page.waitForResponse('**/api/auth/me');
    await password.getByRole('button', { name: '更新密码', exact: true }).click();
    await started;
    try {
      const refreshed = page.waitForResponse('**/api/auth/refresh');
      await page.evaluate(() => window.dispatchEvent(new Event('online')));
      await (await refreshed).finished();
      await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
      await expect(page).toHaveURL(/#\/profile$/);
    } finally {
      release();
    }
    await (await completed).finished();
    const savedToken = () => page.evaluate(() => JSON.parse(localStorage.getItem('dreamina_studio_session_auth') || 'null')?.token);
    if (passwordStatus !== 200) {
      await expect(page).toHaveURL(/#\/login$/);
      expect(await savedToken()).toBeUndefined();
      return;
    }
    await expect.poll(savedToken).toBe('password-token');
    await expect(password.getByText('密码已更新')).toBeVisible();
  });
}

for (const next of ['another account', 'signed out'] as const) {
  test(`a late profile update cannot restore the previous session after switching to ${next}`, async ({ page, context }) => {
    const { errors } = await app(page);
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route('**/api/auth/me', async route => {
      await gate;
      await route.fulfill({ json: { token: 'late-token', user: { ...user, name: 'Old account' } } });
    });
    await page.goto('/#/profile');
    const basic = page.locator('#profile-basic');
    await basic.getByLabel('昵称').fill('Old account');
    const request = page.waitForRequest('**/api/auth/me');
    await basic.getByRole('button', { name: '保存', exact: true }).click();
    await request;
    const peer = await context.newPage();
    await peer.route('**/auth-peer.html', route => route.fulfill({ contentType: 'text/html', body: '<title>Peer</title>' }));
    await peer.goto('/auth-peer.html');
    const expected = next === 'another account' ? { token: 'other-token', user: { ...user, id: 'other-user' } } : null;
    try {
      await peer.evaluate(value => {
        if (value) localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(value));
        else localStorage.removeItem('dreamina_studio_session_auth');
      }, expected);
      await expect(page).toHaveURL(expected ? /#\/create$/ : /#\/login$/);
      const response = page.waitForResponse('**/api/auth/me');
      release();
      await (await response).finished();
      await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
      expect(await peer.evaluate(() => JSON.parse(localStorage.getItem('dreamina_studio_session_auth') || 'null'))).toEqual(expected);
      expect(errors).toEqual([]);
    } finally {
      release();
      await peer.close();
    }
  });
}

test('the profile page shows usage and saves each setting group on its own', async ({ page }) => {
  const state = await app(page);
  await page.addInitScript(() => Object.defineProperty(window, 'showDirectoryPicker', { configurable: true, value: undefined }));
  const settingsCalls = await mockAccount(page);
  const patches: Record<string, unknown>[] = [];
  let revoked = 0;
  await page.route('**/api/auth/me', async (route) => {
    if (route.request().method() !== 'PATCH') return route.fallback();
    const body = route.request().postDataJSON();
    patches.push(body);
    return route.fulfill({ contentType: 'application/json', body: JSON.stringify({ token: 'test-token', user: { ...user, name: body.name ?? user.name } }) });
  });
  await page.route('**/api/auth/revoke-sessions', async (route) => {
    revoked += 1;
    return route.fulfill({ contentType: 'application/json', body: JSON.stringify(auth) });
  });
  await page.goto('/#/profile');

  // Two columns: the summary and section menu sit to the left of the cards.
  const aside = (await page.locator('.profile-aside').boundingBox())!;
  const content = (await page.locator('.profile-content').boundingBox())!;
  expect(aside.x + aside.width).toBeLessThanOrEqual(content.x);
  const profileNav = page.getByRole('navigation', { name: '个人中心分区' });
  await expect(profileNav.getByRole('button')).toHaveCount(9);
  await expect(profileNav.getByRole('button', { name: '两步验证' })).toBeVisible();
  const twoFactor = page.getByRole('region', { name: '两步验证（2FA）' });
  await expect(twoFactor.getByRole('button', { name: '开启两步验证' })).toBeVisible();
  await expect(profileNav.getByRole('button', { name: '下载位置' })).toBeVisible();
  const downloads = page.getByRole('region', { name: '下载位置' });
  await expect(downloads.getByText('浏览器默认')).toBeVisible();
  await expect(downloads.getByRole('button', { name: '选择文件夹' })).toHaveCount(0);

  const usage = page.locator('#profile-usage');
  await expect(usage.getByText('11月生成视频')).toBeVisible();
  await expect(usage.locator('.profile-figure').first()).toContainText('12');
  await expect(usage).toContainText('36 MB / 200 MB');
  await expect(usage).not.toContainText('成功率');
  await expect(page.locator('#profile-devices li')).toHaveCount(2);
  await expect(page.locator('#profile-devices li').first()).toContainText('Windows · Edge');

  const basic = page.locator('#profile-basic');
  await expect(basic.getByLabel('昵称')).toHaveValue('Browser User');
  await expect(basic.getByRole('button', { name: '保存', exact: true })).toBeDisabled();
  await basic.getByLabel('昵称').fill('新的昵称');
  await basic.getByRole('button', { name: '保存', exact: true }).click();
  await expect(basic.getByText('昵称已保存')).toBeVisible();
  await expect(page.getByRole('heading', { name: '新的昵称', level: 1 })).toBeVisible();

  const creation = page.locator('#profile-creation');
  await creation.getByLabel('创作方式').selectOption('text2image');
  await expect(creation.getByLabel('时长')).toHaveCount(0);
  await creation.getByLabel('画幅').selectOption('3:4');
  await creation.getByRole('button', { name: '保存', exact: true }).click();
  await expect(creation.getByText('创作偏好已保存')).toBeVisible();

  const notifications = page.locator('#profile-notifications');
  await notifications.getByRole('switch', { name: '任务完成' }).click();
  await notifications.getByLabel('积分不足提醒线').fill('300');
  await notifications.getByRole('button', { name: '保存', exact: true }).click();
  await expect(notifications.getByText('通知设置已保存')).toBeVisible();
  await expect(notifications.getByRole('switch', { name: '任务完成' })).toHaveAttribute('aria-checked', 'false');

  const password = page.locator('#profile-password');
  await password.getByLabel('当前密码').fill('old-password');
  await password.getByLabel('新密码', { exact: true }).fill('new-password-1');
  await password.getByLabel('确认新密码').fill('new-password-2');
  await password.getByRole('button', { name: '更新密码', exact: true }).click();
  await expect(password.getByText('两次输入的新密码不一致')).toBeVisible();
  await password.getByLabel('确认新密码').fill('new-password-1');
  await password.getByRole('button', { name: '更新密码', exact: true }).click();
  await expect(password.getByText('密码已更新')).toBeVisible();

  const devices = page.locator('#profile-devices');
  await devices.getByRole('button', { name: '退出其他设备' }).click();
  expect(revoked).toBe(0);
  await devices.getByRole('button', { name: '再点一次确认' }).click();
  await expect(devices.getByText('其他设备已退出登录')).toBeVisible();
  expect(revoked).toBe(1);

  expect(patches).toEqual([{ name: '新的昵称' }, { currentPassword: 'old-password', newPassword: 'new-password-1' }]);
  expect(settingsCalls.map((call) => call.body)).toEqual([
    { creationDefaults: { taskType: 'text2image', model: null, ratio: '3:4', resolution: '2k', duration: 5, folderKey: 'folder:unfiled' } },
    { notifications: { taskCompleted: false, taskFailed: true, recharge: true, lowBalance: true }, lowBalanceThreshold: 300 },
  ]);
  expect(state.errors).toEqual([]);
});

test('the director preset has its own optional visual style and saves independently', async ({ page }) => {
  const { errors } = await app(page);
  const settingsCalls = await mockAccount(page);
  await page.goto('/#/profile');

  const creation = page.locator('#profile-creation');
  const directorTab = creation.getByRole('button', { name: 'AI 导演', exact: true });
  const workspaceTab = creation.getByRole('button', { name: '创作台', exact: true });
  const style = creation.getByRole('textbox', { name: '画风预设' });
  const save = creation.getByRole('button', { name: '保存', exact: true });
  await directorTab.click();
  await expect(style).toHaveValue('');
  const frameModel = creation.getByLabel('首尾帧生图模型');
  await expect(frameModel).toHaveValue('5.5');
  await expect(save).toBeDisabled();
  await frameModel.selectOption('4.7');
  await creation.getByLabel('分镜生成方式').selectOption('text2video');
  await creation.getByLabel('画幅').selectOption('9:16');
  await creation.getByLabel('单镜头时长').selectOption('15');
  await creation.getByLabel('分镜生成方式').selectOption('frames2video');
  await expect(creation.getByLabel('画幅')).toHaveValue('9:16');
  await style.fill('水彩质感，柔和自然光');
  await workspaceTab.click();
  await expect(creation.getByLabel('画幅')).toHaveValue('16:9');
  await directorTab.click();
  await expect(style).toHaveValue('水彩质感，柔和自然光');
  await save.click();
  await expect(creation.getByText('AI 导演预设已保存')).toBeVisible();
  expect(settingsCalls[0].body).toEqual({ directorDefaults: {
    taskType: 'frames2video', model: null, ratio: '9:16', resolution: null, duration: 15, style: '水彩质感，柔和自然光', frameImageModel: '4.7',
  } });

  await page.reload();
  await directorTab.click();
  await expect(creation.getByLabel('单镜头时长')).toHaveValue('15');
  await expect(frameModel).toHaveValue('4.7');
  await expect(style).toHaveValue('水彩质感，柔和自然光');
  await style.clear();
  await save.click();
  await expect(creation.getByText('AI 导演预设已保存')).toBeVisible();
  expect(settingsCalls[1].body).toMatchObject({ directorDefaults: { ratio: '9:16', style: '' } });
  expect(errors).toEqual([]);
});

test('profile retry keeps local edits without restoring a stale low balance threshold', async ({ page, context }) => {
  const phone = await context.newPage();
  const desktop = await app(page);
  const narrow = await app(phone);
  const calls = await mockAccount(page, accountSettings, phone);
  let offline = true;
  await phone.route('**/api/auth/me/usage', route => offline ? route.fulfill({ status: 503 }) : route.fallback());
  await page.goto('/#/profile');
  await phone.goto('/#/profile');
  const left = page.locator('#profile-notifications');
  const right = phone.locator('#profile-notifications');
  const threshold = '积分不足提醒线';
  const completed = { name: '任务完成' };
  const save = { name: '保存', exact: true };
  await expect(right.getByLabel(threshold)).toHaveValue('100');
  await right.getByRole('switch', completed).click();
  await left.getByLabel(threshold).fill('275');
  await left.getByRole('button', save).click();
  await expect(left.getByText('通知设置已保存')).toBeVisible();
  await expect(phone.locator('.profile-retry')).toBeVisible();
  offline = false;
  const updated = phone.waitForResponse('**/api/auth/me/settings');
  await phone.getByRole('button', { name: '重新读取' }).click();
  await (await updated).finished();
  await expect(phone.locator('.profile-retry')).toHaveCount(0);
  await right.getByRole('button', save).click();
  await expect(right.getByText('通知设置已保存')).toBeVisible();
  expect(calls[1].body).not.toHaveProperty('lowBalanceThreshold');
  await page.reload();
  await expect(left.getByLabel(threshold)).toHaveValue('275');
  await expect(left.getByRole('switch', completed)).toHaveAttribute('aria-checked', 'false');
  expect([...desktop.errors, ...narrow.errors]).toEqual([]);
});

test('profile saves only edited notification switches on servers with nested PATCH support', async ({ page, context }) => {
  const phone = await context.newPage();
  await phone.setViewportSize({ width: 360, height: 690 });
  const desktop = await app(page);
  const mobile = await app(phone);
  const settings = { ...accountSettings, supportsNotificationPatch: true };
  const calls = await mockAccount(page, settings, phone);
  let failedBody: unknown;
  await phone.route('**/api/auth/me/settings', route => {
    if (route.request().method() !== 'PATCH' || failedBody) return route.fallback();
    failedBody = route.request().postDataJSON();
    return route.fulfill({ status: 503, json: { detail: '设置服务暂时不可用' } });
  });
  await page.goto('/#/profile');
  await phone.goto('/#/profile');
  const left = page.locator('#profile-notifications');
  const right = phone.locator('#profile-notifications');
  const completed = { name: '任务完成' };
  const failed = { name: '任务失败' };
  const save = { name: '保存', exact: true };
  await expect(right.getByRole('switch', completed)).toHaveAttribute('aria-checked', 'true');
  for (const [panel, label] of [[left, completed], [right, failed]] as const) {
    await panel.getByRole('switch', label).click();
    await panel.getByRole('button', save).click();
    if (panel === right) {
      await expect(panel.getByText('设置服务暂时不可用')).toBeVisible();
      await expect(panel.getByRole('switch', failed)).toHaveAttribute('aria-checked', 'false');
      expect(failedBody).toEqual({ notifications: { taskFailed: false } });
      await panel.getByRole('button', save).click();
    }
    await expect(panel.getByText('通知设置已保存')).toBeVisible();
  }
  await page.reload();
  await expect(left.getByRole('switch', completed)).toHaveAttribute('aria-checked', 'false');
  await expect(left.getByRole('switch', failed)).toHaveAttribute('aria-checked', 'false');
  await right.getByRole('switch', failed).click();
  await right.getByRole('button', save).click();
  await expect(right.getByText('通知设置已保存')).toBeVisible();
  expect(calls.map(call => call.body)).toEqual([
    { notifications: { taskCompleted: false } },
    { notifications: { taskFailed: false } },
    { notifications: { taskFailed: true } },
  ]);
  expect([...desktop.errors, ...mobile.errors]).toEqual([]);
});

test('profile notification toggles and threshold edits survive saves from two open devices', async ({ page, context }) => {
  const phone = await context.newPage();
  await phone.setViewportSize({ width: 360, height: 680 });
  const state = await app(page);
  const mobile = await app(phone);
  const calls = await mockAccount(page, accountSettings, phone);
  await page.goto('/#/profile');
  await phone.goto('/#/profile');
  const desktop = page.locator('#profile-notifications');
  const narrow = phone.locator('#profile-notifications');
  const threshold = '积分不足提醒线';
  const completed = { name: '任务完成' };
  const save = { name: '保存', exact: true };
  await expect(narrow.getByLabel(threshold)).toHaveValue('100');
  await desktop.getByLabel(threshold).fill('250');
  await desktop.getByRole('button', save).click();
  await expect(desktop.getByText('通知设置已保存')).toBeVisible();
  await narrow.getByRole('switch', completed).click();
  await narrow.getByRole('button', save).click();
  await expect(narrow.getByText('通知设置已保存')).toBeVisible();
  await page.reload();
  await expect(desktop.getByLabel(threshold)).toHaveValue('250');
  await expect(desktop.getByRole('switch', completed)).toHaveAttribute('aria-checked', 'false');
  expect(calls.map(call => call.body)).toEqual([
    { lowBalanceThreshold: 250 },
    { notifications: { ...accountSettings.notifications, taskCompleted: false } },
  ]);
  expect([...state.errors, ...mobile.errors]).toEqual([]);
});

test('profile distinguishes a failed status from disabled 2FA and keeps the threshold when turning alerts off', async ({ page }) => {
  const { errors } = await app(page);
  const calls = await mockAccount(page);
  await page.setViewportSize({ width: 320, height: 660 });
  await page.route('**/api/auth/me/mfa', route => route.fulfill({ status: 503, json: { detail: '状态读取失败' } }));
  await page.goto('/#/profile');
  const mfa = page.locator('#profile-2fa');
  await expect(mfa.getByText('状态读取失败')).toBeVisible();
  await expect(mfa.getByText('未开启')).toHaveCount(0);
  await page.route('**/api/auth/me/mfa', route => route.fulfill({ json: { enabled: false } }));
  await page.route('**/api/auth/me/mfa/setup', route => route.fulfill({
    json: { secret: 'EXAMPLE', otpauthUri: 'otpauth://totp/Test%20Account?secret=EXAMPLE', recoveryCodes: ['DEMO-ONLY'] },
  }));
  await mfa.getByRole('button', { name: '重新读取两步验证状态' }).click();
  await mfa.getByRole('button', { name: '开启两步验证' }).click();
  await expect(mfa.getByAltText('用于绑定验证器的二维码')).toHaveAttribute('src', /^data:image\/png/);
  await mfa.getByLabel('确认动态码').fill('012 345');
  await expect(mfa.getByLabel('确认动态码')).toHaveValue('012345');
  await expect(mfa.getByRole('button', { name: '确认启用两步验证' })).toBeEnabled();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  await mfa.getByRole('button', { name: '取消' }).click();
  await expect(mfa.locator('code,img')).toHaveCount(0);
  const notifications = page.locator('#profile-notifications');
  await notifications.getByLabel('积分不足提醒线').fill('');
  await notifications.getByRole('switch', { name: '积分不足' }).click();
  await notifications.getByRole('button', { name: '保存' }).click();
  await expect(notifications.getByText('通知设置已保存')).toBeVisible();
  expect(calls.at(-1)?.body).toEqual({ notifications: { ...accountSettings.notifications, lowBalance: false } });
  await page.reload();
  await expect(notifications.getByLabel('积分不足提醒线')).toHaveValue('100');
  await expect(notifications.getByLabel('积分不足提醒线')).toBeDisabled();
  expect(errors).toEqual([]);
});

test('undo clear restores frame order and transition text, but cannot overwrite a new edit', async ({ page }) => {
  const { errors } = await app(page);
  await page.goto('/#/create');
  await page.getByRole('tab', { name: '智能多帧' }).click();
  await page.locator('.single-clip-stage input[type=file]').first().setInputFiles(
    ['river.png', 'boat.png', 'bridge.png'].map(name => ({ name, mimeType: 'image/png', buffer: png })));
  await page.getByLabel('转场 1 提示词').fill('小船靠岸');
  await page.getByLabel('转场 2 提示词').fill('低机位向上摇');
  await page.getByLabel('转场 2 时长（秒）').fill('4');
  const clear = page.locator('.single-composer-clear');
  await clear.click();
  await expect(page.locator('.single-reference-item')).toHaveCount(0);
  const undo = page.getByRole('button', { name: '撤销清空' });
  await undo.click();
  await expect(page.getByLabel('转场 2 提示词')).toHaveValue('低机位向上摇');
  await expect(page.getByLabel('转场 2 时长（秒）')).toHaveValue('4');
  const frames = page.locator('.single-reference-item img');
  await expect(frames).toHaveCount(3);
  await expect(frames.nth(1)).toHaveAttribute('alt', 'boat.png');
  await expect.poll(() => frames.evaluateAll(nodes =>
    nodes.every(img => (img as HTMLImageElement).naturalWidth > 0))).toBe(true);
  await clear.click();
  await page.getByRole('textbox', { name: '文生视频提示词' }).fill('新的镜头');
  await expect(undo).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('a fresh workspace and 清空 start from the saved creation defaults', async ({ page }) => {
  const state = await app(page);
  await mockAccount(page, {
    ...accountSettings,
    creationDefaults: { taskType: 'text2image', model: null, ratio: '3:4', resolution: '2k', duration: 5, folderKey: 'folder:unfiled' },
  });
  await page.goto('/#/create');
  const imagePrompt = page.getByRole('textbox', { name: '文生图提示词' });
  await expect(imagePrompt).toBeVisible();
  await expect(page.getByRole('tab', { name: '文生图', exact: true })).toHaveAttribute('aria-selected', 'true');

  await page.getByRole('radio', { name: '视频', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '文生图提示词' })).toHaveCount(0);
  await page.getByRole('button', { name: '清空', exact: true }).click();
  await expect(imagePrompt).toBeVisible();
  expect(state.errors).toEqual([]);
});

test('the welcome guide points a bubble at each feature and opens 找灵感 at the end', async ({ page }) => {
  const state = await app(page);
  await page.addInitScript(() => sessionStorage.setItem('dreamina_studio_pending_guide_user', 'browser-user'));
  await page.goto('/#/create');
  const guide = page.getByRole('dialog', { name: '新手引导' });
  await expect(guide.getByRole('heading', { name: '选模型，写下第一幕' })).toBeVisible();
  await expect(guide.getByText('当前余额 10,000 积分')).toBeVisible();

  // The bubble's arrow points at the centre of the highlighted control.
  const pointsAt = async (selector: string) => {
    await expect(page.locator('.welcome-guide-arrow')).toBeVisible();
    await expect.poll(async () => {
      const target = (await page.locator(selector).first().boundingBox())!;
      const arrow = (await page.locator('.welcome-guide-arrow').boundingBox())!;
      const spotlight = (await page.locator('.welcome-guide-spotlight').boundingBox())!;
      return Math.abs(arrow.x + arrow.width / 2 - (target.x + target.width / 2)) <= 2
        && spotlight.x <= target.x && spotlight.x + spotlight.width >= target.x + target.width;
    }).toBe(true);
  };
  await pointsAt('.single-dropdown-control.is-model');

  await guide.getByRole('button', { name: '下一步' }).click();
  await expect(guide.getByRole('heading', { name: '确认积分，再点生成' })).toBeVisible();
  await expect(guide.getByText(/当前设置预计消耗 [\d,]+ 积分/)).toBeVisible();
  await pointsAt('.single-submit-button');

  await guide.getByRole('button', { name: '下一步' }).click();
  await expect(guide.getByRole('heading', { name: '让 AI 导演帮你分镜' })).toBeVisible();
  await pointsAt('.agent-header-button');

  await guide.getByRole('button', { name: '下一步' }).click();
  await expect(guide.getByRole('heading', { name: '从参考作品找灵感' })).toBeVisible();
  await pointsAt('.header-toggle[aria-label="找灵感"]');
  await guide.getByRole('button', { name: '打开找灵感' }).click();
  await expect(page.locator('.welcome-guide')).toHaveCount(0);
  expect(await page.evaluate(() => sessionStorage.getItem('dreamina_studio_pending_guide_user'))).toBeNull();
  expect(state.errors).toEqual([]);
});

test('the welcome guide can be skipped with Escape and stays usable on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const state = await app(page);
  await page.addInitScript(() => sessionStorage.setItem('dreamina_studio_pending_guide_user', 'browser-user'));
  await page.goto('/#/create');
  const guide = page.getByRole('dialog', { name: '新手引导' });
  await expect(guide).toBeVisible();
  const bubble = (await page.locator('.welcome-guide-bubble').boundingBox())!;
  expect(bubble.x).toBeGreaterThanOrEqual(0);
  expect(bubble.x + bubble.width).toBeLessThanOrEqual(390);
  await page.keyboard.press('Escape');
  await expect(page.locator('.welcome-guide')).toHaveCount(0);
  expect(state.errors).toEqual([]);
});

test('a new account sees two sample videos and can reuse a sample prompt', async ({ page }) => {
  const state = await app(page);
  await page.goto('/#/create');
  const samples = page.getByRole('region', { name: '看看生成效果' });
  await expect(samples.locator('video')).toHaveCount(2);
  await expect(samples.getByText('示例', { exact: true })).toHaveCount(2);

  await page.getByRole('radio', { name: '图片', exact: true }).click();
  await samples.getByRole('button', { name: '用这个提示词' }).first().click();
  const prompt = page.getByRole('textbox', { name: '文生视频提示词' });
  await expect(prompt).toHaveValue(/江南水乡/);
  expect(state.errors).toEqual([]);
});

test('sample videos stay hidden once the account has history', async ({ page }) => {
  await app(page, { media: true });
  await page.goto('/#/create');
  await expect(page.locator('.single-history-panel')).toBeVisible();
  await expect(page.getByRole('region', { name: '看看生成效果' })).toHaveCount(0);
});

test('director reuses a single turn after an accepted request lost its response across reload', async ({ page }) => {
  const { errors, uploads } = await app(page, { chat: true });
  const turns: { id: string; messages: { id: string; metadata?: { referenceIds: string[] } }[] }[] = [];
  await page.route('**/api/studio-agent/chat', route => {
    turns.push(route.request().postDataJSON());
    // Treat the first request as executed, then lose the acknowledgement.
    return turns.length === 1 ? route.abort('connectionreset') :
      route.fulfill({ status: 503, json: { detail: '服务暂不可用' } });
  });
  await page.goto('/#/create');
  const composer = page.locator('.agent-composer');
  const input = composer.getByLabel('给 AI 导演发消息');
  const send = composer.getByRole('button', { name: '发送', exact: true });
  const prompt = '按这张图试拍一次';
  await input.fill(prompt);
  await composer.locator('input[type=file]').setInputFiles({ name: 'draft.png', mimeType: 'image/png', buffer: png });
  await send.click();
  await expect(page.locator('.agent-error')).toBeVisible();
  await page.reload();
  await expect(input).toHaveValue(prompt);
  await send.click();
  await expect(page.locator('.agent-error')).toBeVisible();
  await input.fill('改成另外一个镜头');
  await send.click();
  await expect.poll(() => turns.length).toBe(3);
  expect(uploads).toHaveLength(1);
  expect(turns.map(t => t.id)).toEqual(Array(3).fill('conversation-test'));
  const ids = turns.map(t => t.messages[0].id);
  expect(ids.every(Boolean)).toBeTruthy();
  expect(turns.map(t => t.messages[0].metadata?.referenceIds)).toEqual(Array(3).fill(['uploaded-1']));
  expect(ids[2]).not.toBe(ids[1]);
  expect(errors).toEqual([]);
  expect(ids[1]).toBe(ids[0]);
});

test('director does not clear an unacknowledged draft and references after early SSE EOF', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  await page.route('**/api/studio-agent/chat', route => route.fulfill({
    contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' },
    body: 'data: {"type":"start","messageId":"partial"}\n\ndata: {"type":"text-start","id":"t"}\n\n'
      + 'data: {"type":"text-delta","id":"t","delta":"回复中断在这里"}\n\n',
  }));
  await page.goto('/#/create');
  const composer = page.locator('.agent-composer');
  const input = composer.getByLabel('给 AI 导演发消息');
  const prompt = '按这张图试拍一次';
  await input.fill(prompt);
  await composer.locator('input[type=file]').setInputFiles({ name: 'draft.png', mimeType: 'image/png', buffer: png });
  await composer.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.getByText('回复中断在这里', { exact: true }).first()).toBeVisible();
  await expect(composer.getByRole('button', { name: '发送', exact: true })).toBeVisible();
  expect(errors).toEqual([]);
  await expect(input).toHaveValue(prompt);
  await expect(composer.getByRole('button', { name: '移除 draft.png' })).toBeVisible();
});

test('a late director upload cannot replace a newer draft from another tab', async ({ page, context }) => {
  const second = await context.newPage();
  const left = await app(page, { chat: true });
  const right = await app(second, { chat: true });
  let release!: () => void;
  const late = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/agent/uploads', async route => {
    await late;
    await route.fallback();
  });
  await page.goto('/#/create');
  const composer = page.locator('.agent-composer');
  await composer.locator('textarea').fill('临时想法');
  const sent = page.waitForRequest('**/api/agent/uploads');
  await composer.locator('input[type=file]').setInputFiles({ name: 'old.png', mimeType: 'image/png', buffer: png });
  await sent;
  const next = second.locator('.agent-composer');
  const prompt = next.locator('textarea');
  try {
    await second.goto('/#/create');
    await expect(prompt).toHaveValue('临时想法');
    await next.getByRole('button', { name: '移除 old.png' }).click();
    await prompt.fill('另一页已经移除参考图');
  } finally {
    release();
  }
  await expect(composer.getByRole('button', { name: '发送', exact: true })).toBeEnabled();
  await second.reload();
  await expect(prompt).toHaveValue('另一页已经移除参考图');
  await expect(next.getByRole('button', { name: '移除 old.png' })).toHaveCount(0);
  // The original tab can still take over with an intentional edit.
  await composer.locator('textarea').fill('重新编辑原方案');
  await page.reload();
  await expect(composer.locator('textarea')).toHaveValue('重新编辑原方案');
  await expect(composer.getByRole('button', { name: '移除 old.png' })).toBeVisible();
  expect([...left.errors, ...right.errors]).toEqual([]);
});

test('a late director receipt cannot erase a newer draft and uploads from a second tab', async ({ page, context }) => {
  const second = await context.newPage();
  const left = await app(page, { chat: true });
  const right = await app(second, { chat: true });
  let release!: () => void;
  const late = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/studio-agent/chat', async route => {
    await late;
    await route.fulfill({ contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' },
      body: 'data: {"type":"finish","finishReason":"stop"}\n\ndata: [DONE]\n\n' });
  });
  await page.goto('/#/create');
  const input = page.locator('.agent-composer textarea');
  await input.fill('先发出的消息');
  const sent = page.waitForRequest('**/api/studio-agent/chat');
  await page.locator('.agent-composer').getByRole('button', { name: '发送', exact: true }).click();
  await sent;
  const next = second.locator('.agent-composer');
  const prompt = next.locator('textarea');
  try {
    await second.goto('/#/create');
    await expect(prompt).toHaveValue('先发出的消息');
    await prompt.fill('第二页刚编辑的镜头');
    await next.locator('input[type=file]').setInputFiles({ name: 'next.png', mimeType: 'image/png', buffer: png });
    await expect(next.getByRole('button', { name: '发送', exact: true })).toBeEnabled();
    await expect.poll(() => right.uploads.length).toBe(1);
  } finally {
    release();
  }
  await expect(input).toHaveValue('');
  await second.reload();
  await expect(prompt).toHaveValue('第二页刚编辑的镜头');
  await expect(next.getByRole('button', { name: '移除 next.png' })).toBeVisible();
  expect([...left.errors, ...right.errors]).toEqual([]);
});

test('the director composer empties on send and gets the message back when the reply is lost', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  const sent: { id: string; metadata?: { referenceIds: string[] } }[] = [];
  let release!: () => void;
  const hold = () => new Promise<void>(resolve => { release = resolve; });
  let pending = hold();
  let ending = '';
  await page.route('**/api/studio-agent/chat', async route => {
    sent.push(route.request().postDataJSON().messages[0]);
    await pending;
    await route.fulfill({ contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' },
      body: `data: {"type":"start"}\n\n${ending}` });
  });
  await page.goto('/#/create');
  const composer = page.locator('.agent-composer');
  const input = composer.locator('textarea');
  const send = composer.getByRole('button', { name: '发送', exact: true });
  await input.fill('拍一只猫');
  await composer.locator('input[type=file]').setInputFiles({ name: 'cat.png', mimeType: 'image/png', buffer: png });
  await expect(send).toBeEnabled();
  await send.click();
  // The reply has not started: the message is in the chat, not in the box.
  await expect(input).toHaveValue('');
  await expect(composer.getByRole('button', { name: '移除 cat.png' })).toHaveCount(0);
  await expect(page.locator('.agent-message-list')).toContainText('拍一只猫');
  await expect.poll(() => sent.length).toBe(1);

  // The connection ends without a finish event.
  release();
  await expect(input).toHaveValue('拍一只猫');
  await expect(composer.getByRole('button', { name: '移除 cat.png' })).toBeVisible();

  // A new draft typed while waiting is never replaced by the failed message.
  pending = hold();
  await send.click();
  await expect(input).toHaveValue('');
  await input.fill('另一个想法');
  await expect.poll(() => sent.length).toBe(2);
  release();
  const swap = page.getByRole('button', { name: '与当前草稿互换' });
  await expect(swap).toBeVisible();
  await expect(input).toHaveValue('另一个想法');
  await page.reload();
  await expect(input).toHaveValue('另一个想法');
  await swap.click();
  await expect(input).toHaveValue('拍一只猫');
  await expect(composer.getByRole('button', { name: '移除 cat.png' })).toBeVisible();

  // Reloading while the reply is pending restores the message being sent.
  pending = hold();
  await swap.click();
  await page.getByRole('button', { name: '不再保留' }).click();
  await input.fill('刷新前发送');
  await send.click();
  await expect(input).toHaveValue('');
  await expect.poll(() => sent.length).toBe(3);
  await page.reload();
  release();
  await expect(input).toHaveValue('刷新前发送');
  ending = 'data: {"type":"finish","finishReason":"stop"}\n\ndata: [DONE]\n\n';
  await send.click();
  await expect.poll(() => sent.length).toBe(4);
  await expect(input).toHaveValue('');
  await expect(page.getByText('上次回复未确认', { exact: false })).toHaveCount(0);

  // Every unchanged resend is the same message to the server.
  expect(sent[1].id).toBe(sent[0].id);
  expect(sent[1].metadata?.referenceIds).toEqual(sent[0].metadata?.referenceIds);
  expect(sent[3].id).toBe(sent[2].id);
  expect(sent[2].id).not.toBe(sent[0].id);
  expect(errors).toEqual([]);
});

test('director isolates a late reply when switching conversations and reuses the unresolved turn', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  const ids: string[] = [];
  let release!: () => void;
  const delayed = new Promise<void>(resolve => { release = resolve; });
  let received!: () => void;
  const sent = new Promise<void>(resolve => { received = resolve; });
  await page.route('**/api/studio-agent/chat', async route => {
    ids.push(route.request().postDataJSON().messages[0].id);
    received();
    await delayed;
    await route.fulfill({ contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' },
      body: 'data: {"type":"finish","finishReason":"stop"}\n\ndata: [DONE]\n\n' });
  });
  await page.goto('/#/create');
  const panel = page.getByRole('complementary', { name: 'AI 导演' });
  const input = panel.getByRole('textbox', { name: '给 AI 导演发消息' });
  await input.fill('第一条已发送');
  await panel.getByRole('button', { name: '发送', exact: true }).click();
  await sent;
  const interrupted = page.waitForEvent('requestfailed', request => request.url().endsWith('/studio-agent/chat'));
  try {
    await panel.getByRole('button', { name: '新对话' }).click();
    await expect(input).toHaveValue('');
    await input.fill('第二条未发送');
  } finally {
    release();
  }
  await interrupted;
  await expect(input).toHaveValue('第二条未发送');
  await panel.getByRole('button', { name: '历史对话' }).click();
  await panel.getByRole('button', { name: /^Long chat/ }).click();
  await expect(input).toHaveValue('第一条已发送');
  await panel.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  expect(errors).toEqual([]);
  expect(ids).toEqual([ids[0], ids[0]]);
});

test('director keeps a failed turn through SSE errors but changes it after new media or completion', async ({ page }) => {
  const { errors, uploads } = await app(page, { chat: true });
  const turns: { id: string; ref: string }[] = [];
  await page.route('**/api/studio-agent/chat', route => {
    const { messageId, messages: [message] } = route.request().postDataJSON();
    expect(message.id).toBe(messageId);
    turns.push({ id: message.id, ref: message.metadata.referenceIds[0] });
    const event = turns.length <= 2 ? { type: 'error', errorText: '暂时无法回复' } :
      { type: 'finish', finishReason: 'stop' };
    return route.fulfill({ contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' },
      body: 'data: ' + JSON.stringify(event) + '\r\n\r\ndata: [DONE]\r\n\r\n' });
  });
  await page.goto('/#/create');
  const composer = page.locator('.agent-composer');
  const input = composer.getByLabel('给 AI 导演发消息');
  const send = composer.getByRole('button', { name: '发送', exact: true });
  const prompt = '用同名但不同的图片试拍一次';
  const upload = async (buffer: Buffer) => composer.locator('input[type=file]').setInputFiles({
    name: 'draft.png', mimeType: 'image/png', buffer,
  });
  await input.fill(prompt);
  await upload(png);
  for (let n = 1; n <= 2; n++) {
    await send.click();
    await expect.poll(() => turns.length).toBe(n);
    await expect(page.locator('.agent-error')).toContainText('暂时无法回复');
    await expect(input).toHaveValue(prompt);
  }
  await composer.getByRole('button', { name: '移除 draft.png' }).click();
  await upload(Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=', 'base64'));
  await send.click();
  await expect(input).toHaveValue('');
  expect(uploads).toHaveLength(2);
  expect(uploads[0]).not.toBe(uploads[1]);
  expect(turns[0]).toEqual(turns[1]);
  expect(turns[2].ref).not.toBe(turns[0].ref);
  expect(turns[2].id).not.toBe(turns[0].id);
  expect(errors).toEqual([]);
});

test('director sends the same text as a new turn only after successful completion', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  const ids: string[] = [];
  await page.route('**/api/studio-agent/chat', route => {
    ids.push(route.request().postDataJSON().messages[0].id);
    return route.fulfill({ contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' },
      body: 'data: {"type":"finish","finishReason":"stop"}\n\ndata: [DONE]\n\n' });
  });
  await page.goto('/#/create');
  const composer = page.locator('.agent-composer');
  const input = composer.getByLabel('给 AI 导演发消息');
  for (let n = 0; n < 2; n++) {
    await input.fill('再来一次');
    await composer.getByRole('button', { name: '发送', exact: true }).click();
    await expect(input).toHaveValue('');
    // The box clears on send, before the request goes out.
    await expect.poll(() => ids.length).toBe(n + 1);
  }
  expect(ids[0]).not.toBe(ids[1]);
  expect(errors).toEqual([]);
});

test('director draft and uploaded attachment survive a refresh in an unsent conversation', async ({ page }) => {
  await app(page, { chat: true });
  await page.goto('/#/create');
  const panel = page.getByRole('complementary', { name: 'AI 导演' });
  await panel.getByRole('button', { name: '新对话' }).click();
  const message = panel.getByRole('textbox', { name: '给 AI 导演发消息' });
  await message.fill('最后一个镜头需要保留咖啡杯的倒影');
  await panel.locator('input[type=file]').setInputFiles({ name: 'look.png', mimeType: 'image/png', buffer: png });
  await expect(panel.getByRole('button', { name: '移除 look.png' })).toBeVisible();
  await expect(panel.getByRole('button', { name: '发送', exact: true })).toBeEnabled();
  await page.reload();
  await expect(message).toHaveValue('最后一个镜头需要保留咖啡杯的倒影');
  await expect(panel.getByRole('button', { name: '移除 look.png' })).toBeVisible();
});

test('phone deletion card distinguishes matching titles by ID and dismisses without approving', async ({ page }) => {
  const state = await app(page, { chat: true });
  await page.setViewportSize({ width: 320, height: 700 });
  const ids = ['agent-1798544099123-cc329dee', 'agent-1798544099123-cc329def', 'agent-1798544099124-cc329def'];
  const view = {
    kind: 'delete_runs', actionId: 'check-removal', status: 'pending', updatedAt: 1,
    runs: ids.map((runId, index) => ({ runId, idea: index < 2 ? '雨夜霓虹街道慢镜头' : '', taskLabel: '文生视频', status: 'completed' })),
  };
  const decisions: string[] = [];
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', messages: [{ id: 'remove', role: 'assistant', parts: [
      { type: 'tool-propose_delete_runs', toolCallId: 'review', state: 'output-available', output: view },
    ] }] },
  }));
  await page.route('**/api/studio-agent/actions/check-removal', (route) => route.fulfill({ json: view }));
  await page.route('**/api/studio-agent/actions/check-removal/*', (route) => {
    const decision = route.request().url().split('/').at(-1)!;
    decisions.push(decision);
    return route.fulfill({ json: { ...view, updatedAt: 2, status: 'dismissed' } });
  });
  await page.goto('/#/create');
  await page.getByRole('navigation', { name: '主导航' }).getByRole('button', { name: 'AI 导演', exact: true }).click();
  const card = page.locator('.agent-action-card.change.danger');
  await expect(card.getByRole('button', { name: '确认删除' })).toBeVisible();
  await expect(card.getByText('删除后记录和生成结果都无法恢复。')).toBeVisible();
  for (const id of ids) {
    const label = card.getByText(id, { exact: true });
    await expect(label).toBeVisible();
    await expect(card.getByRole('button', { name: '打开任务 ' + id, exact: true })).toBeVisible();
    expect(await label.evaluate((node) => node.scrollWidth <= node.clientWidth && node.scrollHeight <= node.clientHeight)).toBe(true);
  }
  expect(decisions).toEqual([]);
  await card.getByRole('button', { name: '不用了' }).click();
  await expect(card.getByText('已取消', { exact: true })).toBeVisible();
  expect(decisions).toEqual(['dismiss']);
  expect(state.errors).toEqual([]);
});

test('director exposes the full estimate and edits a video shot before paying for images', async ({ page }) => {
  await app(page, { chat: true });
  const image = { index: 0, title: '咖啡馆参考', mediaType: 'image', prompt: '清晨咖啡馆', credits: 12 };
  const video = { index: 1, title: '推向杯口', mediaType: 'video', prompt: '咖啡杯和水汽',
    composition: '低机位推近', cut: '切到窗外', duration: 5, credits: 25 };
  const last = { index: 2, title: '窗外', mediaType: 'video', prompt: '窗外夕阳', duration: 5, credits: 30 };
  let view = { kind: 'generation_plan', actionId: 'editable', status: 'pending', title: '广告',
    phase: 'references', updatedAt: 1, shots: [image], videoShots: [video, last], videoShotCount: 2,
    videoDuration: 10, projectCredits: 67, remainingCredits: 12, videoCredits: 55, autoFollow: true };
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', messages: [{ id: 'plan', role: 'assistant', parts: [
      { type: 'tool-propose_production_plan', toolCallId: 'plan', state: 'output-available', output: view },
    ] }] },
  }));
  await page.route('**/api/studio-agent/actions/editable', (route) => route.fulfill({ json: view }));
  await page.route('**/api/studio-agent/actions/editable/shots/1/edit', (route) => {
    const payload = route.request().postDataJSON();
    expect(payload.prompt).toBe('暖色咖啡杯和清晰的水汽');
    expect(payload.expectedUpdatedAt).toBe(1);
    view = { ...view, updatedAt: 2, videoShots: [{ ...video, prompt: payload.prompt }, last] };
    return route.fulfill({ json: view });
  });
  await page.goto('/#/create');
  const upcoming = page.getByRole('region', { name: '后续视频分镜与整案估价' });
  await expect(upcoming.getByText('视频预计 55 积分 · 整案预计 67 积分')).toBeVisible();
  const first = upcoming.locator('.agent-plan-shot').first();
  await expect(first.getByText('低机位推近', { exact: false })).toBeHidden();
  await first.getByRole('button', { name: /镜头详情/ }).click();
  await expect(first.getByText('低机位推近', { exact: false })).toBeVisible();
  await first.getByRole('button', { name: '编辑', exact: true }).click();
  await expect(page.getByRole('button', { name: '确认生图（12 积分）' })).toBeDisabled();
  await expect(page.getByText('请先保存或取消编辑')).toBeVisible();
  await first.getByRole('textbox', { name: '生成提示词' }).fill('暖色咖啡杯和清晰的水汽');
  await first.getByRole('button', { name: '保存分镜' }).click();
  await expect(first.getByText('暖色咖啡杯和清晰的水汽')).toBeVisible();
  await expect(upcoming.getByRole('button', { name: /^(上移|下移) / })).toHaveCount(0);
  await page.getByText('生成设置', { exact: true }).click();
  await expect(page.getByText('每项最多 30 次。', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: '确认生图（12 积分）' })).toBeEnabled();
});

test('the composer presents director choices with selected feedback and sends an answer', async ({ page }) => {
  // The selected choice confirms itself with an animation, which this test checks.
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await app(page, { chat: true });
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', messages: [{ id: 'choice', role: 'assistant', parts: [{
      type: 'tool-ask_clarification', toolCallId: 'choice', state: 'output-available',
      output: { question: '你希望做哪种作品？', options: [
        { label: '竖屏广告', detail: '展示咖啡的卖点' }, { label: '剧情短片', detail: '以角色故事展开' },
      ] },
    }] }] },
  }));
  let sent: unknown;
  await page.route('**/api/studio-agent/chat', (route) => {
    sent = route.request().postDataJSON();
    return route.fulfill({
      contentType: 'text/event-stream', headers: { 'x-vercel-ai-ui-message-stream': 'v1' }, body: 'data: [DONE]\n\n',
    });
  });
  await page.goto('/#/create');
  const composer = page.locator('.agent-composer');
  const question = composer.getByRole('region', { name: '你希望做哪种作品？' });
  const answer = question.getByRole('button', { name: /竖屏广告/ });
  await expect(answer).toBeEnabled();
  await expect(composer.getByRole('textbox', { name: '给 AI 导演发消息' })).toHaveAttribute('placeholder', /直接写下你的答案/);
  await expect(page.locator('.agent-message-list').getByRole('button', { name: /竖屏广告/ })).toHaveCount(0);
  await answer.focus();
  await page.keyboard.press('Enter');
  await expect(answer).toHaveAttribute('aria-pressed', 'true');
  await expect(answer).toHaveCSS('animation-name', 'agent-choice-confirm');
  await expect.poll(() => sent).toMatchObject({ messages: [
    { role: 'user', parts: [{ type: 'text', text: '「你希望做哪种作品？」我选择：竖屏广告' }] },
  ] });
  await expect(question).toBeHidden();
  await expect(page.locator('.agent-message-list .agent-asked-question')).toHaveText('你希望做哪种作品？');
});


test('director quotes a single video take and lets the user adopt the result', async ({ page }) => {
  await app(page, { chat: true });
  const shot = { index: 0, title: '收尾', mediaType: 'video', duration: 5, prompt: '咖啡杯收尾', credits: 10, state: 'waiting' };
  let view = { kind: 'generation_plan', actionId: 'takes', status: 'pending', updatedAt: 1,
    title: '广告', remainingCredits: 10, shots: [shot], autoFollow: true };
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', messages: [{ id: 'takes-plan', role: 'assistant', parts: [
      { type: 'tool-propose_production_plan', toolCallId: 'takes-plan', state: 'output-available', output: view },
    ] }] },
  }));
  await page.route('**/api/studio-agent/actions/takes', (route) => route.fulfill({ json: view }));
  await page.route('**/api/studio-agent/actions/takes/shots/0/takes/quote?kind=frame', (route) => {
    // Another tab edited the duration without changing the price or prompt.
    view = { ...view, updatedAt: 2, shots: [{ ...shot, duration: 4 }] };
    return route.fulfill({ json: { credits: 3, updatedAt: 2 } });
  });
  await page.route('**/api/studio-agent/actions/takes/shots/0/takes/quote?kind=video', (route) => route.fulfill({ json: { credits: 10, updatedAt: 2 } }));
  const take = { id: 'take-1', kind: 'video', status: 'completed', url: '/take-video.webm' };
  await page.route('**/take-video.webm', (route) => route.fulfill({ contentType: 'video/webm', body: previewClip }));
  await page.route('**/api/studio-agent/actions/takes/shots/0/takes', (route) => {
    expect(route.request().postDataJSON()).toMatchObject({ kind: 'video', expectedCredits: 10, expectedUpdatedAt: 2 });
    view = { ...view, updatedAt: 3, shots: [{ ...view.shots[0], takes: [take] }] };
    return route.fulfill({ json: view });
  });
  await page.route('**/api/studio-agent/actions/takes/shots/0/takes/select', (route) => {
    expect(route.request().postDataJSON()).toEqual({ runId: 'take-1', expectedUpdatedAt: 3 });
    view = { ...view, status: 'completed', updatedAt: 4, remainingCredits: 0,
      shots: [{ ...view.shots[0], takes: [take], state: 'succeeded', preferredRunId: take.id }] };
    return route.fulfill({ json: view });
  });
  await page.goto('/#/create');
  await page.getByRole('button', { name: /镜头详情.*收尾/ }).click();
  await page.getByRole('button', { name: '出构图', exact: true }).click();
  const quote = page.getByRole('group', { name: '试生成报价' });
  await expect(page.getByRole('alert').filter({ hasText: '方案已更新' })).toBeVisible();
  await expect(quote).toHaveCount(0);
  await page.getByRole('button', { name: '出构图', exact: true }).click();
  await expect(quote.getByText('构图预览 3 积分')).toBeVisible();
  await quote.getByRole('button', { name: '取消', exact: true }).click();
  await page.getByRole('button', { name: '试生成视频', exact: true }).click();
  await expect(page.getByText('视频试拍 10 积分')).toBeVisible();
  await page.getByRole('button', { name: '确认试生成' }).click();
  await expect(page.locator('.agent-take-grid video')).toHaveAttribute('src', take.url);
  await page.getByRole('button', { name: '采用此版本' }).click();
  await expect(page.getByText('视频 1 · 已采用')).toBeVisible();
});

test('the latest plan opens with an outline, and a new plan opens after the previous one was folded', async ({ page }) => {
  await app(page, { chat: true });
  const base = { kind: 'generation_plan', status: 'pending', remainingCredits: 10,
    shots: [{ index: 0, title: '镜头一', mediaType: 'video', prompt: '咖啡特写', credits: 10 }] };
  const oldPlan = { ...base, actionId: 'old-pin', title: '旧版咖啡方案', createdAt: 1, updatedAt: 3 };
  const plan = { ...base, actionId: 'latest-pin', title: '当前咖啡方案', createdAt: 2, updatedAt: 2 };
  const nextPlan = { ...base, actionId: 'next-pin', title: '新版咖啡方案', createdAt: 3, updatedAt: 4 };
  const planMessage = (output: typeof plan) => ({ id: output.actionId, role: 'assistant', parts: [
    { type: 'tool-propose_production_plan', toolCallId: output.actionId, state: 'output-available', output },
  ] });
  const latestPlan = { ...plan, shots: undefined };
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => {
    const older = new URL(route.request().url()).searchParams.has('before');
    return route.fulfill({ json: {
      id: 'conversation-test', version: 1, updatedAt: 1, latestPlan, before: older ? null : 2,
      messages: older ? [planMessage(oldPlan), planMessage(plan)] : [{
        id: 'continues', role: 'assistant', parts: [{ type: 'text', text: '继续讨论细节。' }],
      }],
    } });
  });
  for (const candidate of [oldPlan, plan, nextPlan]) {
    await page.route('**/api/studio-agent/actions/' + candidate.actionId, (route) => route.fulfill({ json: candidate }));
  }
  await page.route('**/api/studio-agent/chat', (route) => {
    const part = { toolCallId: 'fresh-plan' };
    const stream = [
      { type: 'start', messageId: 'fresh-message' },
      { type: 'tool-input-available', ...part, toolName: 'propose_production_plan', input: {} },
      { type: 'tool-output-available', ...part, output: nextPlan },
      { type: 'finish', finishReason: 'stop' },
    ].map((event) => 'data: ' + JSON.stringify(event) + '\n\n').join('') + 'data: [DONE]\n\n';
    return route.fulfill({ contentType: 'text/event-stream',
      headers: { 'x-vercel-ai-ui-message-stream': 'v1' }, body: stream });
  });

  await page.goto('/#/create');
  const pinned = page.getByRole('region', { name: '最新方案' });
  const toggle = pinned.getByRole('button', { name: /^最新方案/ });
  const sheet = page.getByRole('region', { name: '方案详情' });
  await expect(sheet.getByRole('heading', { name: '当前咖啡方案' })).toBeVisible();
  const firstShot = sheet.getByRole('button', { name: /镜头详情.*镜头一/ });
  await expect(firstShot).toBeVisible();

  await page.getByRole('button', { name: '查看更早消息' }).click();
  await expect(page.locator('.agent-message-list').getByText('旧版咖啡方案')).toBeVisible();
  await expect(page.locator('.agent-message-list').getByRole('tablist')).toHaveCount(0);
  await expect(page.locator('.agent-message-list').getByText('当前咖啡方案')).toHaveCount(0);
  await expect(firstShot).toBeVisible();
  await pinned.getByRole('button', { name: '收起方案' }).click();
  await expect(firstShot).toBeHidden();

  await page.getByRole('button', { name: '返回最新消息' }).click();
  await expect(toggle).toHaveText(/当前咖啡方案/);
  await page.getByRole('textbox', { name: '给 AI 导演发消息' }).fill('再来一个新版');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(sheet.getByRole('heading', { name: '新版咖啡方案' })).toBeVisible();
  await expect(firstShot).toHaveAttribute('aria-expanded', 'false');
  await expect(page.locator('.agent-message-list').getByText('新版咖啡方案')).toHaveCount(0);
});

test('desktop plan floats outside chat, expands over the composer and folds back without losing either draft', async ({ page }) => {
  await app(page, { chat: true });
  const plan = { kind: 'generation_plan', actionId: 'wide-plan', title: '宽屏制作方案', status: 'pending', updatedAt: 1,
    remainingCredits: 80, shots: Array.from({ length: 8 }, (_, index) => ({
      index, title: '分镜 ' + (index + 1), mediaType: 'video', duration: 5, credits: 10,
      prompt: '咖啡特写，窗边的暖光透过杯身。',
    })) };
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', latestPlan: { ...plan, shots: undefined }, messages: Array.from({ length: 35 }, (_, index) => ({
      id: 'conversation-message-' + index, role: index % 2 ? 'assistant' : 'user', parts: [{ type: 'text', text: '消息 ' + index }],
    })) },
  }));
  await page.route('**/api/studio-agent/actions/wide-plan', (route) => route.fulfill({ json: plan }));

  await page.goto('/#/create');
  const pinned = page.getByRole('region', { name: '最新方案' });
  const toggle = pinned.getByRole('button', { name: /^最新方案/ });
  const opened = page.getByRole('region', { name: '方案详情' });
  const splitter = page.getByRole('separator', { name: '拖动调整 AI 导演宽度' });
  const chat = page.locator('.agent-message-list');
  const draft = page.getByRole('textbox', { name: '给 AI 导演发消息' });
  const assets = page.getByRole('complementary', { name: '资产库' });
  const workspace = page.locator('.workspace-main-area');
  const greeting = page.getByRole('heading', { name: '你好，想创作什么？' });
  await page.getByRole('button', { name: '打开资产库' }).click();
  await expect(assets).toBeVisible();
  const collapse = pinned.getByRole('button', { name: '收起方案' });
  await expect(collapse).toHaveAttribute('aria-expanded', 'true');
  await expect(opened.getByRole('tab', { name: '分镜大纲' })).toHaveAttribute('aria-selected', 'true');
  await collapse.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect(opened).toHaveCount(0);
  await expect(workspace).toBeVisible();
  await draft.fill('请保留这段未发送的修改意见');
  const floating = (await toggle.boundingBox())!;
  const sidebar = (await page.getByRole('complementary', { name: 'AI 导演' }).boundingBox())!;
  expect(floating.x + floating.width).toBeLessThan(sidebar.x);
  await toggle.press('Enter');
  await expect(collapse).toBeFocused();
  // The plan opens in the creation column above the title and composer, which stay on the page.
  await expect(opened).toBeVisible();
  await expect(workspace).toBeVisible();
  await expect(assets).toBeVisible();
  await expect(chat).toBeVisible();
  await expect(opened.getByRole('button', { name: '确认并生成（80 积分）' })).toBeInViewport();
  await opened.getByRole('button', { name: '更多方案选项' }).click();
  await opened.getByRole('button', { name: '制作参数与费用' }).click();
  await expect(opened.getByRole('region', { name: '本方案生成参数' })).toContainText('5 秒');
  await opened.getByRole('tab', { name: '分镜大纲' }).click();
  const sheet = (await opened.boundingBox())!;
  expect(sheet.x + sheet.width).toBeLessThanOrEqual(sidebar.x + 1);
  expect(sheet.y + sheet.height).toBeLessThanOrEqual((await greeting.boundingBox())!.y);
  // The wheel over the plan scrolls the page on towards the composer.
  await page.mouse.move(sheet.x + sheet.width / 2, 500);
  await page.mouse.wheel(0, 800);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
  await page.evaluate(() => window.scrollTo(0, 0));
  await opened.locator('.agent-plan-shot').first().getByRole('button', { name: /镜头详情/ }).click();
  await opened.locator('.agent-plan-shot').first().getByRole('button', { name: '编辑', exact: true }).click();
  const draftTitle = opened.getByRole('textbox', { name: '镜头标题' });
  await draftTitle.fill('未保存的分镜标题');
  await collapse.press('Space');
  await expect(toggle).toBeFocused();
  await expect(opened).toHaveCount(0);
  await expect(workspace).toBeVisible();
  await expect(assets).toBeVisible();
  await expect(draft).toHaveValue('请保留这段未发送的修改意见');
  await expect.poll(async () => Math.round((await toggle.boundingBox())!.x)).toBe(Math.round(floating.x));
  await splitter.press('End');
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await toggle.click();
  await expect(draftTitle).toHaveValue('未保存的分镜标题');
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator('.agent-floating-plan')).toHaveCount(0);
  await expect(page.locator('.agent-chat .agent-pinned-toggle')).toBeVisible();
});

test('director retry switch keeps the displayed revision and discloses a previous spending limit', async ({ page }) => {
  await app(page, { chat: true });
  const action = '/api/studio-agent/actions/retry-switch';
  const limited = '本次有预算或次数限制，自动重试已关闭。再次生成需要手动确认。';
  const view = { kind: 'generation_plan', actionId: 'retry-switch', title: '雨夜咖啡馆', status: 'running',
    autoFollow: false, autoExecute: true, updatedAt: 170.125, remainingCredits: 0,
    shots: [{ index: 0, title: '镜头一', mediaType: 'video', duration: 5, credits: 10, prompt: '咖啡杯', state: 'generating' }] };
  const sent: Record<string, unknown>[] = [];
  const snapshot = () => ({ ...view, ...(!view.autoFollow ? { retryNotice: limited } : {}) });
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', latestPlan: snapshot(), messages: [] },
  }));
  await page.route('**' + action, (route) => route.fulfill({ json: snapshot() }));
  await page.route('**' + action + '/autopilot', (route) => {
    const body = route.request().postDataJSON();
    sent.push(body);
    if (sent.length === 1) {
      view.updatedAt = 180.25;
      view.title = '其他设备已关闭重试';
      return route.fulfill({ status: 409, json: { detail: '方案已更新，请核对最新分镜和积分后再操作' } });
    }
    view.updatedAt += 1;
    view.autoFollow = body.enabled;
    return route.fulfill({ json: snapshot() });
  });
  await page.goto('/#/create');
  const row = page.locator('.agent-follow-state:visible').first();
  const start = row.getByRole('button', { name: '开启自动重试' });
  await expect(start).toBeVisible();
  const warning = await row.innerText();
  await start.click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0]).toMatchObject({ enabled: true, expectedUpdatedAt: 170.125 });
  expect(warning).toContain('本次有预算或次数限制');
  expect(warning).toContain('可能额外扣积分');
  await expect(page.getByText('其他设备已关闭重试', { exact: true }).first()).toBeVisible();
  await expect(start).toBeEnabled();
  expect(sent).toHaveLength(1);
  await start.click();
  const stop = row.getByRole('button', { name: '停止自动重试' });
  await expect(stop).toBeVisible();
  expect(sent[1]).toMatchObject({ enabled: true, expectedUpdatedAt: 180.25 });
  await stop.click();
  await expect(start).toBeVisible();
  expect(sent[2]).toMatchObject({ enabled: false });
  expect(sent).toHaveLength(3);
});

test('a revised plan makes the floating card flash and read 已更新 until it is opened', async ({ page }) => {
  await app(page, { chat: true });
  let revised = false;
  const base = { kind: 'generation_plan', actionId: 'live-plan', title: '雨夜咖啡馆', status: 'running', updatedAt: 1,
    remainingCredits: 0, shots: [{ index: 0, title: '镜头一', mediaType: 'video', duration: 5, credits: 10, prompt: '雨夜窗边的咖啡杯。', state: 'generating' }] };
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', latestPlan: { ...base, shots: undefined }, messages: [] },
  }));
  await page.route('**/api/studio-agent/actions/live-plan', (route) => route.fulfill({ json: revised
    ? { ...base, updatedAt: 3, shots: [...base.shots, { index: 1, title: '镜头二', mediaType: 'video', duration: 5, credits: 10, prompt: '咖啡杯里的倒影。', state: 'waiting' }] }
    : { ...base, updatedAt: 2, shots: [{ ...base.shots[0], attempt: 2 }] } }));

  await page.goto('/#/create');
  const pinned = page.getByRole('region', { name: '最新方案' });
  const toggle = pinned.getByRole('button', { name: /^最新方案/ });
  await expect(page.getByRole('button', { name: /镜头详情.*镜头一/ })).toBeVisible();
  await pinned.getByRole('button', { name: '收起方案' }).click();
  await expect(toggle).toContainText('雨夜咖啡馆');
  // Loading the plan and a shot's progress are not updates.
  await expect(toggle).not.toHaveClass(/has-update/);
  revised = true;
  await expect(toggle).toHaveClass(/has-update/, { timeout: 10000 });
  await expect(toggle).toContainText('已更新');
  await expect(toggle.locator('.agent-plan-flash')).toHaveCount(1);
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await toggle.click();
  await expect(page.getByRole('region', { name: '方案详情' }).getByRole('button', { name: /镜头详情.*镜头二/ })).toBeVisible();
  await pinned.getByRole('button', { name: '收起方案' }).click();
  await expect(toggle).not.toHaveClass(/has-update/);
  await expect(toggle).not.toContainText('已更新');
});

test('the image preview zooms with the wheel around the pointer and pans while zoomed', async ({ page }) => {
  await app(page);
  const images = ['/api/outputs/zoom-1.png'];
  const run = {
    id: 'zoom-run', idea: '缩放预览', creationMode: 'single', taskType: 'text2image', mediaType: 'image', status: 'completed',
    ratio: '1:1', generateNum: 1, createdAt: Date.now() / 1000, scenes: [{ status: 'completed', mediaUrls: images }],
  };
  const folder = {
    kind: 'folder', id: 'folder:unfiled', title: '未归档', system: true, time: run.createdAt,
    shotCount: 1, counts: { completed: 1, active: 0, failed: 0 }, downloadCount: 1, covers: [run], runs: [run], plans: [],
  };
  const picture = await page.evaluate(async () => {
    const canvas = document.createElement('canvas');
    canvas.width = 600;
    canvas.height = 600;
    const context = canvas.getContext('2d')!;
    context.fillStyle = '#4f56d3';
    context.fillRect(0, 0, 600, 600);
    return canvas.toDataURL('image/png').split(',')[1];
  });
  await page.route('**/api/agent/history?*', (route) => route.fulfill({ json: {
    items: [folder], nextCursor: null, total: 1, counts: { all: 1, single: 1, director: 0, failed: 0 },
  } }));
  await page.route('**/api/agent/history/group?*', (route) => route.fulfill({ json: { ...folder, total: 1 } }));
  await page.route('**/api/agent/runs/zoom-run', (route) => route.fulfill({ json: run }));
  await page.route('**/api/outputs/zoom-*.png', (route) => route.fulfill({ contentType: 'image/png', body: Buffer.from(picture, 'base64') }));

  await page.goto('/#/create');
  await page.getByRole('button', { name: /打开「未归档」/ }).click();
  await page.getByRole('button', { name: '查看缩放预览' }).click();
  await page.locator('.single-image-result').getByRole('img', { name: '生成结果 1' }).click();
  const dialog = page.getByRole('dialog', { name: '生成结果 1' });
  const image = dialog.getByRole('img', { name: '生成结果 1' });
  await expect.poll(() => image.evaluate((node: HTMLImageElement) => node.naturalWidth)).toBeGreaterThan(0);
  const reset = dialog.getByRole('button', { name: /^适应窗口/ });
  await expect(reset).toHaveText('100%');
  const before = (await image.boundingBox())!;
  const point = { x: before.x + before.width * 0.25, y: before.y + before.height * 0.25 };
  const pageScroll = await page.evaluate(() => window.scrollY);
  await page.mouse.move(point.x, point.y);
  await page.mouse.wheel(0, -400);
  await expect(reset).not.toHaveText('100%');
  const zoomed = (await image.boundingBox())!;
  expect(zoomed.width).toBeGreaterThan(before.width * 1.5);
  // The point under the pointer stays under it.
  expect(Math.abs((point.x - zoomed.x) / zoomed.width - 0.25)).toBeLessThan(0.02);
  expect(Math.abs((point.y - zoomed.y) / zoomed.height - 0.25)).toBeLessThan(0.02);
  // The page behind did not scroll.
  expect(await page.evaluate(() => window.scrollY)).toBe(pageScroll);
  await page.mouse.down();
  await page.mouse.move(point.x + 60, point.y + 40, { steps: 4 });
  await page.mouse.up();
  const panned = (await image.boundingBox())!;
  expect(panned.x).toBeGreaterThan(zoomed.x + 30);
  await page.keyboard.press('0');
  await expect(reset).toHaveText('100%');
  await dialog.getByRole('button', { name: '放大' }).click();
  await expect(reset).toHaveText('140%');
  await image.dblclick();
  await expect(reset).toHaveText('100%');
  await image.dblclick();
  await expect(reset).toHaveText('250%');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
});

// The rest of the suite runs with reduced motion (playwright.config.ts); these
// check the motion itself and that every animated element ends where it should.
test.describe('motion', () => {
  test.use({ reducedMotion: 'no-preference' });

  // Exit animations last 130–150 ms. Under load the click can finish after
  // removal, so observe the actual animation and closing state before clicking.
  async function expectAnimatedExit(target: Locator, name: string, close: () => Promise<void>) {
    const exit = await target.evaluateHandle(element => {
      const state = { element, animation: '' };
      element.addEventListener('animationstart', event => {
        if (event.target === element && element.getAttribute('data-state') === 'closing') {
          state.animation = (event as AnimationEvent).animationName;
        }
      });
      return state;
    });
    try {
      await close();
      await expect.poll(() => exit.evaluate(state => [state.animation, state.element.isConnected])).toEqual([name, false]);
      await expect(target).toHaveCount(0);
    } finally {
      await exit.dispose();
    }
  }

  test('menus grow out of their trigger and animate out before unmounting', async ({ page }) => {
    await app(page);
    await page.goto('/#/create');
    await expect.poll(() => page.evaluate(() => document.documentElement.dataset.motion)).toBe('full');
    const trigger = page.getByRole('button', { name: /^模型：/ });
    await trigger.click();
    const menu = page.locator('.single-dropdown-menu');
    await expect(menu).toBeVisible();
    expect(await menu.evaluate((node) => node.getAnimations().map((animation) => (animation as CSSAnimation).animationName)))
      .toContain('studio-menu-in');
    await expectAnimatedExit(menu, 'studio-menu-out', () => page.keyboard.press('Escape'));
    await expect(trigger).toBeFocused();
  });

  test('one pill slides between task kinds and lands on the chosen one', async ({ page }) => {
    await app(page);
    await page.goto('/#/create');
    const kinds = page.getByRole('radiogroup', { name: '生成类型' });
    await expect(kinds).toHaveAttribute('data-indicator', 'ready');
    const image = kinds.getByRole('radio', { name: '图片' });
    await image.click();
    await expect.poll(() => kinds.evaluate((node) => node.getAnimations({ subtree: true })
      .some((animation) => (animation as CSSTransition).transitionProperty === 'translate'))).toBe(true);
    const target = await image.evaluate((node: HTMLElement) => `${node.offsetLeft}px`);
    await expect.poll(() => kinds.evaluate((node) => getComputedStyle(node, '::before').translate.split(' ')[0])).toBe(target);
    await expect(page.getByRole('tablist', { name: '选择任务类型' })).toHaveAttribute('data-indicator', 'ready');
  });

  test('result images end fully visible and the preview closes back into its tile', async ({ page }) => {
    await app(page);
    const images = ['/api/outputs/motion-1.png', '/api/outputs/motion-2.png'];
    const run = {
      id: 'motion-run', idea: '动效预览', creationMode: 'single',
      taskType: 'text2image', mediaType: 'image', status: 'completed', ratio: '1:1',
      generateNum: 2, createdAt: Date.now() / 1000,
      scenes: [{ status: 'completed', mediaUrls: images }],
    };
    const folder = {
      kind: 'folder', id: 'folder:unfiled', title: '未归档', system: true, time: run.createdAt,
      shotCount: 1, counts: { completed: 1, active: 0, failed: 0 }, downloadCount: 1,
      covers: [run], runs: [run], plans: [],
    };
    await page.route('**/api/agent/history?*', (route) => route.fulfill({ json: {
      items: [folder], nextCursor: null, total: 1, counts: { all: 1, single: 1, director: 0, failed: 0 },
    } }));
    await page.route('**/api/agent/history/group?*', (route) => route.fulfill({ json: { ...folder, total: 1 } }));
    await page.route('**/api/agent/runs/motion-run', (route) => route.fulfill({ json: run }));
    await page.route('**/api/outputs/motion-*.png', (route) => route.fulfill({ contentType: 'image/png', body: png }));

    await page.goto('/#/create');
    await page.getByRole('button', { name: /打开「未归档」/ }).click();
    await page.getByRole('button', { name: '查看动效预览' }).click();
    const results = page.locator('.single-image-result img');
    await expect(results).toHaveCount(2);
    for (const image of await results.all()) {
      await expect(image).toHaveClass(/is-(focus|instant)/);
      await expect.poll(() => image.evaluate((node) => getComputedStyle(node).opacity)).toBe('1');
    }
    const tileImage = page.locator('.single-image-result').nth(1).getByRole('img', { name: '生成结果 2' });
    await tileImage.click();
    const dialog = page.getByRole('dialog', { name: '生成结果 2' });
    await expect(dialog).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(dialog).toHaveCount(0);
    await expect.poll(() => page.evaluate(() => document.documentElement.dataset.transition ?? '')).toBe('');
    await expect.poll(() => tileImage.evaluate((node: HTMLElement) => node.style.viewTransitionName)).toBe('');
  });

  test('reduced motion stops movement, and the 个人中心 choice overrides the system', async ({ page }) => {
    await app(page);
    await page.goto('/#/profile');
    const motionCard = page.getByRole('region', { name: '界面动效' });
    const setting = motionCard.getByRole('combobox', { name: '动态效果' });
    await expect(setting).toHaveValue('system');
    const state = () => page.evaluate(() => ({
      motion: document.documentElement.dataset.motion,
      rise: getComputedStyle(document.documentElement).getPropertyValue('--studio-rise').trim(),
    }));
    await expect.poll(state).toEqual({ motion: 'full', rise: '6px' });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await expect.poll(state).toEqual({ motion: 'reduce', rise: '0px' });
    await setting.selectOption('full');
    await expect.poll(state).toEqual({ motion: 'full', rise: '6px' });
    await page.reload();
    await expect(page.getByRole('region', { name: '界面动效' }).getByRole('combobox', { name: '动态效果' })).toHaveValue('full');
    await expect.poll(state).toEqual({ motion: 'full', rise: '6px' });
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.getByRole('region', { name: '界面动效' }).getByRole('combobox', { name: '动态效果' }).selectOption('reduce');
    await expect.poll(state).toEqual({ motion: 'reduce', rise: '0px' });
  });

  test('Windows studio rail indicator, settings menu, section collapse and dialogs animate cleanly', async ({ page }) => {
    await app(page);
    await page.route('**/api/agent/folders', (route) => route.fulfill({
      json: {
        folders: [
          { key: 'folder:unfiled', name: '未归档', runCount: 1, system: true },
          { key: 'folder:motion', name: '动效项目', runCount: 2 },
        ],
      },
    }));
    await page.goto('/?desktop=1#/create');
    await expect.poll(() => page.evaluate(() => document.documentElement.dataset.motion)).toBe('full');
    // Sampling getAnimations() misses a 200-320 ms animation on a slow machine, so record the starts.
    await page.evaluate(() => {
      const started: { name: string; target: Element }[] = [];
      Object.assign(window, { startedMotion: started });
      document.addEventListener('transitionrun', (event) => started.push({ name: event.propertyName, target: event.target as Element }), true);
      document.addEventListener('animationstart', (event) => started.push({ name: event.animationName, target: event.target as Element }), true);
    });
    const expectMotion = (target: Locator, name: string) => expect.poll(() => target.evaluate((node, motion) => (
      (window as unknown as { startedMotion: { name: string; target: Element }[] }).startedMotion
        .some((entry) => entry.name === motion && entry.target === node)
    ), name)).toBe(true);

    const modeSwitch = page.getByRole('radiogroup', { name: '工作模式' });
    await expect(modeSwitch).toHaveAttribute('data-indicator', 'ready');
    const directorRadio = modeSwitch.getByRole('radio', { name: '导演' });
    await directorRadio.click();
    await expectMotion(modeSwitch, 'translate');
    const targetX = await directorRadio.evaluate((node) => `${Math.round((node as HTMLElement).offsetLeft)}px`);
    await expect.poll(() => modeSwitch.evaluate((node) => {
      const x = getComputedStyle(node, '::before').translate.split(' ')[0];
      return `${Math.round(parseFloat(x))}px`;
    })).toBe(targetX);
    await modeSwitch.getByRole('radio', { name: '创作' }).click();

    const navigation = page.getByRole('navigation', { name: '工作台导航' });
    const railNav = navigation.locator('.dt-rail-nav');
    const tasksButton = navigation.getByRole('button', { name: '任务记录' });
    await tasksButton.click();
    await expect(railNav).toHaveAttribute('data-indicator', 'ready');

    const assetsButton = navigation.getByRole('button', { name: /资产库/ });
    await page.evaluate(() => { (window as unknown as { startedMotion: unknown[] }).startedMotion.length = 0; });
    await assetsButton.click();
    await expectMotion(railNav, 'translate');
    const targetY = await assetsButton.evaluate((node) => {
      const navRect = node.closest('.dt-rail-nav')!.getBoundingClientRect();
      return `${Math.round(node.getBoundingClientRect().top - navRect.top)}px`;
    });
    await expect.poll(() => railNav.evaluate((node) => {
      const parts = getComputedStyle(node, '::before').translate.split(' ');
      const y = parts[1] ?? parts[0];
      return `${Math.round(parseFloat(y))}px`;
    })).toBe(targetY);
    await expect.poll(() => page.evaluate(() => document.documentElement.dataset.transition ?? '')).toBe('');

    const folderToggle = navigation.getByRole('button', { name: '项目文件夹' });
    const folderList = navigation.locator('#dt-folder-list');
    await expect(folderList).toBeVisible();
    await expectAnimatedExit(folderList, 'dt-section-out', () => folderToggle.click());

    const settingsTrigger = navigation.getByRole('button', { name: '设置', exact: true });
    await settingsTrigger.click();
    const menu = navigation.getByRole('region', { name: '桌面设置' });
    await expect(menu).toBeVisible();
    await expectMotion(menu, 'studio-menu-in');
    await expectAnimatedExit(menu, 'studio-menu-out', () => page.keyboard.press('Escape'));

    await settingsTrigger.click();
    await menu.getByRole('button', { name: /服务器连接/ }).click();
    const dialog = page.locator('.server-sheet');
    await expect(dialog).toBeVisible();
    await expectMotion(dialog, 'studio-dialog-in');
    await expectAnimatedExit(dialog, 'studio-dialog-out', () => dialog.getByRole('button', { name: '关闭服务器配置' }).click());
  });
});

async function openStoryPlan(page: Page, phone = false, attempts: object[] = []) {
  const { errors } = await app(page, { chat: true });
  await page.setViewportSize(phone ? { width: 390, height: 844 } : { width: 2048, height: 990 });
  await page.addInitScript(() => {
    localStorage.setItem('dreamina_studio_agent_width', '680');
    localStorage.setItem('dreamina_asset_library_width', '400');
  });
  const references = ['蓝发少女', '银发妈妈', '红沙发客厅', '奶瓶'].map((role, index) => ({
    mediaType: 'image', role, id: 'ref-story-' + index, name: role + '.png',
  }));
  const scenes = [
    ['开场：端奶瓶的娇小妈妈', '固定机位中景，红拉扣沙发居中，蓝发少女窝在沙发内，妈妈从画面左侧入画。'],
    ['拉锯：不许躲，张嘴啊', '固定机位双人近景，妈妈坐在沙发边，轻轻捧住女儿的脸。'],
    ['投降：真香，一滴不剩', '双人特写，两人靠近，蒸汽在二人之间上升。'],
    ['收尾：明天继续哦', '镜头回到中景，妈妈擦嘴摸头，女儿露出藏不住的笑意。'],
  ];
  const plan = {
    kind: 'generation_plan', actionId: 'demo-story', updatedAt: 1, phase: 'video', status: 'completed', videoDuration: 60,
    title: '《不许躲，喝完它》1 分钟温馨母女小剧场（换装重制版）',
    summary: '原方案的 4 个镜头各重试 30 次后重新制作。保留红沙发客厅与玻璃奶瓶两张原图，先补 2 张人物参考图。全片 4 镜 × 15 秒，16:9，720p，全能参考 novel_seedance2.0fast_vip。用固定机位和快节奏对白，拍出母女间一场温柔的拉锯战。',
    shots: scenes.map(([title, composition], index) => ({
      index: index + 2, title, mediaType: 'video', taskType: 'multimodal2video', taskLabel: '全能参考',
      model: 'novel_seedance2.0fast_vip', ratio: '16:9', resolution: '720p', credits: 90, duration: 15,
      references, composition, prompt: '画风：温暖柔和的手绘质感\n' + composition + ' 茶几上有一只玻璃杯。',
      draft: { directorStyle: '温暖柔和的手绘质感' }, state: 'succeeded', status: 'submitted',
      run: { id: 'run-scene-' + index, status: 'completed', hasResult: true },
      ...(index === 1 && attempts.length ? { history: attempts, attempt: attempts.length + 1 } : {}),
    })),
    referenceShots: references.slice(0, 2).map((ref, index) => ({
      index, title: ref.role, mediaType: 'image', prompt: '人物定妆图', generatedReferenceId: ref.id,
      credits: 6, state: 'succeeded', run: { id: 'look-' + index, status: 'completed', hasResult: true },
    })),
  };
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, route => route.fulfill({
    json: { id: 'conversation-test', latestPlan: plan, updatedAt: 1, messages: [
      { id: 'demo-message', role: 'assistant', parts: [{ type: 'text', text: '四个镜头都完成了。' }] },
    ] },
  }));
  await page.route('**/api/studio-agent/actions/demo-story', route => route.fulfill({ json: plan }));
  await page.route('**/api/agent/uploads/ref-story-*/thumb*', route => route.fulfill({ contentType: 'image/png', body: png }));
  await page.route('**/api/agent/runs/run-scene-*', route => {
    const id = route.request().url().split('/').pop();
    return route.fulfill({ json: { id, status: 'completed', finalVideoUrl: '/' + id + '.webm' } });
  });
  await page.route('**/run-scene-*.webm', route => route.fulfill({ contentType: 'video/webm', body: previewClip }));
  await page.goto('/#/create');
  const glName = await page.evaluate(() => {
    const gl = document.createElement('canvas').getContext('webgl');
    const ext = gl?.getExtension('WEBGL_debug_renderer_info');
    return gl && ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'unknown';
  });
  console.log('Storyboard WebGL renderer', glName);
  if (phone) await page.getByRole('navigation', { name: '主导航' }).getByRole('button', { name: 'AI 导演', exact: true }).click();
  else await page.getByRole('button', { name: '打开资产库' }).click();
  const pinned = page.getByRole('region', { name: '最新方案' });
  if (phone) {
    await expect(page.getByRole('textbox', { name: '给 AI 导演发消息' })).toBeVisible();
    await pinned.getByRole('button', { name: /^最新方案/ }).click();
  } else {
    await expect(pinned.getByRole('button', { name: '收起方案' })).toHaveAttribute('aria-expanded', 'true');
  }
  const card = (phone ? pinned : page.getByRole('region', { name: '方案详情' })).locator('.agent-action-card.plan');
  await expect(card).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  return { card, errors };
}

for (const phone of [false, true]) {
  test(`director shows each Jimeng rejection after a successful retry on ${phone ? 'phone' : 'desktop'}`, async ({ page }) => {
    const messages = [
      '第2张参考图中的蓝发角色涉及游戏IP，未通过本次版权审核。',
      '输入内容可能涉及第三方享有权利的内容。',
      '第1、2张参考图中的角色涉及游戏IP，未通过本次版权审核。',
    ];
    const attempts = Array.from({ length: 28 }, (_, i) => ({
      attempt: i + 1, outcome: 'failed', prompt: '原始提示词' + i, reason: '原样重试',
      error: i === 0 ? JSON.stringify({ fail_reason: '生成结果未通过即梦内容审核，请调整提示词或参考素材',
        upstream: { data: { items: [{ error_message: messages[0], key: 'private-key' }] } } }) : '即梦反馈：' + messages[i % 3],
    }));
    const { card, errors } = await openStoryPlan(page, phone, attempts);
    await card.getByRole('button', { name: /镜头详情.*拉锯/ }).click();
    const history = card.locator('.agent-plan-history');
    await history.getByText(/查看 28 次失败原因/).click();
    const rows = history.locator('li');
    await expect(rows).toHaveCount(28);
    await expect(rows.first()).toContainText('第 28 次 · 失败');
    for (const i of [0, 1, 2, 27]) {
      await expect(rows.nth(i).locator('small')).toHaveText('即梦反馈：' + messages[(27 - i) % 3]);
    }
    await expect(history).not.toContainText('private-key');
    await history.scrollIntoViewIfNeeded();
    expect(await history.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    await history.screenshot({ path: 'test-results/rejection-' + (phone ? 'phone' : 'desktop') + '.png' });
    await rows.last().getByText('查看本次提示词与重试说明').click();
    await expect(rows.last().getByText('原始提示词0')).toBeVisible();
    expect(errors).toEqual([]);
  });
}

test('storyboard overview keeps the story visible and moves production details behind controls', async ({ page }) => {
  const { card, errors } = await openStoryPlan(page);
  const story = card.getByRole('tabpanel', { name: '分镜大纲' });
  const details = story.getByRole('button', { name: /镜头详情/ });
  await expect(card.getByRole('heading', { name: '不许躲，喝完它' })).toBeVisible();
  await expect(card.getByRole('button', { name: '连播' })).toBeVisible();
  await expect(card.locator('.plan-frame canvas:not([hidden])')).toHaveCount(4);
  await expect(card.getByRole('tab', { name: '分镜大纲' })).toHaveAttribute('aria-selected', 'true');
  await expect(details).toHaveCount(4);
  await expect(story.locator('.plan-shot-toggle[aria-expanded="true"]')).toHaveCount(0);
  await expect(card.getByText(/原方案的 4 个镜头/)).toBeHidden();
  await expect(card.getByText(/90 积分/).first()).toBeHidden();
  await expect(card.getByRole('button', { name: '编辑', exact: true })).toHaveCount(0);
  expect((await card.boundingBox())!.height).toBeLessThan(570);
  await page.screenshot({ path: 'test-results/plan-desktop.png' });
  await card.screenshot({ path: 'test-results/plan-overview.png' });
  await card.getByRole('button', { name: '收起方案详情' }).click();
  await expect(card.getByRole('tablist')).toHaveCount(0);
  expect((await card.boundingBox())!.height).toBeLessThan(265);
  await card.getByRole('button', { name: '展开4 个分镜' }).click();
  await expect(details).toHaveCount(4);
  await expect(story.locator('.agent-reference-tile')).toHaveCount(0);
  await expect(story.locator('.plan-shot-time')).toHaveText(['00:00 – 00:15', '00:15 – 00:30', '00:30 – 00:45', '00:45 – 01:00']);
  await expect(story.getByRole('button', { name: /打开结果/ })).toHaveCount(4);
  await page.setViewportSize({ width: 2048, height: 1220 });
  await details.first().click();
  await expect(story.getByRole('button', { name: '编辑', exact: true })).toHaveCount(1);
  await expect(story.getByText('参考图 4 张')).toBeVisible();
  await expect(story.locator('.agent-reference-tile')).toHaveCount(4);
  await expect(story.getByText('90 积分', { exact: true })).toBeVisible();
  await card.screenshot({ path: 'test-results/plan-open.png' });
  await story.getByRole('button', { name: /镜头详情.*真香/ }).click();
  await expect(story.getByRole('button', { name: /收起详情/ })).toHaveCount(1);
  await expect(story.getByRole('button', { name: /镜头详情.*开场/ })).toHaveAttribute('aria-expanded', 'false');
  await card.getByRole('tab', { name: '分镜大纲' }).press('ArrowRight');
  const assets = card.getByRole('tabpanel', { name: /参考素材/ });
  await expect(assets).toBeVisible();
  await expect(assets.getByRole('button', { name: /镜头详情/ })).toHaveCount(2);
  await expect(assets.locator('.agent-reference-tile')).toHaveCount(4);
  await expect(assets.locator('.agent-reference-tile img')).toHaveCount(4);
  await expect(card.getByRole('tab', { name: /参考素材/ })).toHaveText('参考素材4');
  await card.getByRole('tab', { name: /参考素材/ }).press('ArrowRight');
  const info = card.getByRole('tabpanel', { name: '制作详情' });
  await expect(info.getByText(/原方案的 4 个镜头/)).toBeVisible();
  await expect(info.getByText(/温柔的拉锯战/)).toBeVisible();
  await expect(info.getByText('90 积分')).toHaveCount(4);
  await info.getByText('查看画风原文').click();
  await expect(info.getByText('温暖柔和的手绘质感', { exact: true })).toBeVisible();
  await card.screenshot({ path: 'test-results/plan-information.png' });
  await card.getByRole('tab', { name: '制作详情' }).press('Home');
  await story.getByRole('button', { name: /收起详情/ }).click();
  await page.mouse.move(0, 0);
  await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
  await card.screenshot({ path: 'test-results/plan-dark.png' });
  await page.route('**/api/agent/runs/run-scene-2', route => route.fulfill({
    json: { id: 'run-scene-2', creationMode: 'single', taskType: 'text2video', idea: '第三镜的结果',
      mediaType: 'video', status: 'completed', stage: 'completed', createdAt: 1, updatedAt: 1,
      scenes: [{ status: 'completed', mediaUrls: ['/scene-three.webm'] }], finalVideoUrl: '/scene-three.webm' },
  }));
  await page.route('**/scene-three.webm', route => route.fulfill({ contentType: 'video/webm', body: previewClip }));
  await story.getByRole('button', { name: /打开结果.*真香/ }).click();
  await expect(page.locator('.single-result-panel video')).toHaveAttribute('src', /scene-three\.webm/);
  await expect(card).toBeHidden();
  expect(errors).toEqual([]);
});

test('storyboard player opens at the selected shot, advances, and links back to its details', async ({ page }) => {
  const { card, errors } = await openStoryPlan(page);
  const player = page.getByRole('dialog', { name: '方案审片' });
  await card.getByRole('button', { name: /预览第 2 镜/ }).click();
  await expect(player).toBeVisible();
  const active = player.locator('[aria-current=true]');
  await expect(active).toContainText('收尾');
  await expect.poll(() => player.locator('.reel-stage video').evaluate((video: HTMLVideoElement) => video.ended)).toBe(true);
  await player.getByRole('button', { name: '上一镜' }).click();
  await player.getByRole('button', { name: '静音' }).click();
  await expect(player.getByRole('button', { name: '取消静音' })).toBeVisible();
  await player.getByRole('button', { name: '参考素材' }).click();
  await expect(player).toHaveCount(0);
  await expect(card.getByRole('tabpanel', { name: /参考素材/ })).toBeVisible();
  await card.getByRole('button', { name: '连播' }).click();
  await expect(player).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(player).toHaveCount(0);
  await expect(card.getByRole('button', { name: '连播' })).toBeFocused();
  await card.getByRole('button', { name: /查看分镜.*真香/ }).click();
  await expect(card.getByRole('button', { name: /收起详情.*真香/ })).toBeVisible();
  await card.getByRole('button', { name: '收起方案详情' }).click();
  await expect(card.getByRole('tablist')).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('pending story keeps the quote in view while review settings and shot costs stay secondary', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  await page.setViewportSize({ width: 1440, height: 900 });
  const plan = {
    kind: 'generation_plan', actionId: 'pending-film', updatedAt: 3, status: 'pending', videoDuration: 30,
    title: '雨停之前', summary: '一把留在末班车上的伞，让两位错过彼此的老朋友在清晨重逢。',
    autoFollow: true, remainingCredits: 60, creditBalance: 300, reviewRetries: 1,
    shots: ['末班车上的一把伞', '桥下等雨的人', '久别重逢'].map((title, index) => ({
      index, title, mediaType: 'video', duration: 10, taskType: 'text2video', taskLabel: '文生视频',
      prompt: '雨滴在玻璃上滑落，窗外灯光逐渐亮起。', state: 'waiting', credits: 20,
    })),
  };
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, route => route.fulfill({
    json: { id: 'conversation-test', updatedAt: 1, latestPlan: plan, messages: [] },
  }));
  let completed = false;
  await page.route('**/api/studio-agent/actions/pending-film', route => route.fulfill({ json: completed ? {
    ...plan, updatedAt: 5, status: 'completed',
    shots: plan.shots.map((shot, index) => ({
      ...shot, state: 'succeeded', run: { id: 'last-' + index, status: 'completed' },
      preferredRunId: 'chosen-' + index, takes: [
        { kind: 'video', id: 'last-' + index, status: 'completed', url: '/last-' + index + '.webm' },
        { kind: 'video', id: 'chosen-' + index, status: 'completed', url: '/chosen-' + index + '.webm' },
      ],
    })),
  } : plan }));
  const loaded = new Set<string>();
  await page.route(/\/(chosen|last)-\d+\.webm$/, route => {
    loaded.add(new URL(route.request().url()).pathname);
    return route.fulfill({ contentType: 'video/webm', body: previewClip });
  });
  await page.route('**/api/studio-agent/actions/pending-film/approve', route => route.fulfill({
    json: { ...plan, status: 'running', updatedAt: 4 },
  }));
  await page.goto('/#/create');
  const card = page.getByRole('region', { name: '方案详情' });
  const submit = card.getByRole('button', { name: '确认并生成（60 积分）' });
  const review = card.getByRole('combobox', { name: '画面审阅自动重拍次数' });
  await expect(submit).toBeInViewport();
  await expect(card.getByText(plan.summary)).toBeVisible();
  await expect(card.getByRole('tabpanel', { name: '分镜大纲' })).toBeVisible();
  await expect(card.getByRole('button', { name: '3 个分镜' })).toHaveAttribute('aria-expanded', 'true');
  await expect(review).toHaveCount(0);
  await expect(card.locator('footer')).toContainText('审阅重拍最多另需 60 积分');
  await card.locator('.studio-plan').screenshot({ path: 'test-results/plan-pending.png' });
  const stack = card.getByRole('button', { name: /查看当前镜头/ });
  await expect(stack).toHaveAccessibleName(/末班车上的一把伞/);
  const box = (await stack.boundingBox())!;
  await page.mouse.move(box.x + box.width * .8, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * .3, box.y + box.height / 2, { steps: 5 });
  await page.mouse.up();
  await expect(stack).toHaveAccessibleName(/桥下等雨的人/);
  await expect(card.getByRole('button', { name: /镜头详情/ })).toHaveCount(3);
  await expect(card.getByRole('button', { name: /收起详情/ })).toHaveCount(0);
  await stack.press('ArrowLeft');
  await card.getByRole('button', { name: '上一镜' }).click();
  await expect(stack).toHaveAccessibleName(/久别重逢/);
  await stack.click();
  await expect(card.getByRole('button', { name: /收起详情.*久别重逢/ })).toBeVisible();
  await card.getByRole('button', { name: '下一镜' }).click();
  await expect(card.getByRole('button', { name: /收起详情.*末班车上的一把伞/ })).toBeVisible();
  await card.getByRole('button', { name: '收起方案详情' }).click();
  await card.getByText('生成设置', { exact: true }).click();
  await review.selectOption('2');
  await card.getByText('生成设置', { exact: true }).click();
  await expect(card.locator('footer')).toContainText('审阅重拍最多另需 120 积分');
  const accepted = page.waitForRequest('**/api/studio-agent/actions/pending-film/approve');
  await submit.click();
  expect((await accepted).postDataJSON()).toMatchObject({ expectedCredits: 60, reviewRetries: 2, expectedUpdatedAt: 3 });
  await expect(card.getByRole('button', { name: '停止自动重试' })).toBeVisible();
  await expect(card.getByRole('progressbar')).toBeVisible();
  expect(loaded.size).toBe(0);
  completed = true;
  await expect(card.getByRole('button', { name: '连播' })).toBeVisible({ timeout: 10000 });
  await expect(stack).toHaveCount(0);
  await expect(card.getByRole('tablist')).toHaveCount(0);
  await expect(card.locator('.plan-frame canvas:not([hidden])')).toHaveCount(3);
  expect([...loaded].sort()).toEqual(['/chosen-0.webm', '/chosen-1.webm', '/chosen-2.webm']);
  const player = page.getByRole('dialog', { name: '方案审片' });
  const played = await page.evaluateHandle(() => {
    const clips: string[] = [];
    document.addEventListener('ended', event => {
      if (event.target instanceof HTMLVideoElement && event.target.matches('.reel-stage video')) {
        clips.push(new URL(event.target.currentSrc).pathname);
      }
    }, true);
    return clips;
  });
  await card.getByRole('button', { name: '连播' }).click();
  await expect.poll(() => played.jsonValue()).toEqual(['/chosen-0.webm', '/chosen-1.webm', '/chosen-2.webm']);
  await player.getByRole('button', { name: '关闭预览' }).click();
  await card.getByRole('button', { name: /预览第 3 镜/ }).click();
  await expect(player.locator('.reel-stage video')).toHaveAttribute('src', '/chosen-2.webm');
  await player.getByRole('button', { name: '关闭预览' }).click();
  expect(errors).toEqual([]);
});

test('phone storyboard stays compact and scrolls within the plan drawer', async ({ page }) => {
  const { card, errors } = await openStoryPlan(page, true);
  const outline = card.getByRole('tabpanel', { name: '分镜大纲' });
  await expect(card.locator('.plan-frame canvas:not([hidden])')).toHaveCount(4);
  await page.screenshot({ path: 'test-results/plan-phone.png' });
  await card.getByRole('button', { name: /预览第 4 镜/ }).click();
  const player = page.getByRole('dialog', { name: '方案审片' });
  await expect(player.locator('.reel-stage video')).toHaveAttribute('src', '/run-scene-3.webm');
  expect(await player.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
  await player.getByRole('button', { name: '关闭预览' }).click();
  await expect(outline).toBeVisible();
  await expect(outline.getByRole('button', { name: /镜头详情/ })).toHaveCount(4);
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 700 });
    for (const tab of await card.getByRole('tab').all()) {
      await tab.click();
      expect(await card.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
    }
    await card.getByRole('tab', { name: '分镜大纲' }).click();
    await outline.getByRole('button', { name: /镜头详情.*拉锯/ }).click();
    await expect(card.getByText('参考图 4 张')).toBeVisible();
    expect(await card.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
    await outline.getByRole('button', { name: /收起详情/ }).click();
  }
  expect(errors).toEqual([]);
});

test('a long storyboard scrolls horizontally and recovers expired video links while previewing', async ({ page }) => {
  const { errors } = await app(page, { chat: true });
  const plan = { kind: 'generation_plan', actionId: 'long-story', title: '沿海公路', status: 'completed', updatedAt: 1,
    shots: Array.from({ length: 9 }, (_, index) => ({
      index, title: '沿海公路很长的一段分镜标题 ' + index, mediaType: 'video', duration: 5, state: 'succeeded',
      preferredRunId: 'scene-' + index, takes: [{ id: 'scene-' + index, kind: 'video', url: '/old-' + index + '.webm' }],
    })) };
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, route => route.fulfill({
    json: { id: 'conversation-test', latestPlan: plan, messages: [] },
  }));
  await page.route('**/api/studio-agent/actions/long-story', route => route.fulfill({ json: plan }));
  await page.route('**/old-*.webm', route => route.fulfill({ status: 403 }));
  await page.route('**/api/agent/runs/scene-*', route => {
    const id = route.request().url().split('/').pop();
    return route.fulfill({ json: { id, finalVideoUrl: '/fresh-' + id + '.webm' } });
  });
  await page.route('**/fresh-scene-*.webm', route => route.fulfill({ contentType: 'video/webm', body: previewClip }));
  await page.goto('/#/create');
  const card = page.getByRole('region', { name: '方案详情' }).locator('.studio-plan');
  const track = card.locator('.plan-frames');
  await expect(track.locator('canvas:not([hidden])').first()).toBeVisible();
  expect(await card.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
  await card.getByRole('button', { name: '向后浏览分镜' }).click();
  await expect.poll(() => track.evaluate(node => node.scrollLeft)).toBeGreaterThan(50);
  await card.getByRole('button', { name: /预览第 9 镜/ }).click();
  const player = page.getByRole('dialog', { name: '方案审片' });
  await expect(player.locator('.reel-stage video')).toHaveAttribute('src', '/fresh-scene-8.webm');
  await expect(player.locator('[aria-current=true]')).toBeInViewport();
  await player.locator('.reel-detail').click();
  await expect(card.getByRole('button', { name: /收起详情 · 9/ })).toBeInViewport();
  expect(errors).toEqual([]);
});

test('an opened shot shows its details below the selected story beat', async ({ page }) => {
  await app(page, { chat: true });
  const prompt = [
    '虚拟现实写实风格，写实三维虚拟角色渲染，柔和暖光，浅景深。参考 @小挽昼 还原银发少女的面部、发型与服装，参考 @菲欧妮 还原金发少女的手与服装细节，参考 @沙发场景 还原房间与沙发。',
    '房间是红色暗花壁纸配深色木护墙板，午后柔光从左侧窗户斜洒进来，背景是红色菱格绗缝天鹅绒沙发和一只橙黄色花纹方枕。',
    '画面是大特写。银白色蓬松短卷发的少女侧脸占据画面左侧：金色的琥珀色大眼睛，睫毛纤长，皮肤白皙，鬓边垂着一缕卷发，头顶戴着白色蕾丝荷叶边女仆风头饰，两侧别着黑色三角猫耳状发夹和深蓝缎带蝴蝶结。',
    '画面右侧伸进一只戴白色波点眼罩的金发少女的手：手指修长白皙，袖口是白色海军领短款外套的藏蓝滚边宽袖。',
  ].join('\n\n');
  const plan = { kind: 'generation_plan', actionId: 'detail-plan', title: '耳语与指尖', status: 'pending', updatedAt: 1,
    remainingCredits: 270, shots: ['镜头一：凑近耳畔', '镜头二：指尖拨开鬓边发丝', '镜头三：颈后系紧丝带'].map((title, index) => ({
      index, title, mediaType: 'video', taskType: 'omni_reference', taskLabel: '全能参考', model: 'seedance2.0fast_vip',
      duration: 15, ratio: '16:9', resolution: '720p', credits: 90, prompt,
      composition: '大特写，浅景深，焦点锁定在手指与银色发丝；手从画面右侧缘入画，镜头极缓推近。',
      cut: index === 1 ? '指尖拨开耳侧，切到过肩视角。' : '',
    })) };
  await page.route(/\/api\/studio-agent\/conversations\/conversation-test(?:\?|$)/, (route) => route.fulfill({
    json: { id: 'conversation-test', latestPlan: { ...plan, shots: undefined }, messages: [] },
  }));
  await page.route('**/api/studio-agent/actions/detail-plan', (route) => route.fulfill({ json: plan }));

  await page.goto('/#/create');
  const shots = page.getByRole('region', { name: '方案详情' }).locator('.agent-plan-shot');
  await expect(shots).toHaveCount(3);
  const second = shots.nth(1);
  await second.getByRole('button', { name: /镜头详情/ }).click();
  await expect(second.getByRole('button', { name: /收起详情/ })).toBeVisible();
  await expect(second.getByRole('list', { name: '生成参数' }).getByRole('listitem')).toHaveText(
    ['全能参考', 'Seedance 2.0 Fast VIP', '15 秒', '16:9 · 720p']);
  await expect(second.getByText('指尖拨开耳侧，切到过肩视角。')).toBeVisible();

  // The prompt reads at card size and stops at eight lines until it is expanded.
  const box = second.getByRole('region', { name: '完整提示词' });
  const text = box.locator('.agent-full-prompt');
  const size = () => text.evaluate((node) => ({ font: getComputedStyle(node).fontSize, shown: node.clientHeight, full: node.scrollHeight }));
  const clamped = await size();
  expect(clamped.font).toBe('13px');
  expect(clamped.shown).toBeLessThanOrEqual(Math.ceil(13 * 1.75 * 8) + 1);
  expect(clamped.full).toBeGreaterThan(clamped.shown);
  const more = box.getByRole('button', { name: '展开全文' });
  await more.click();
  await expect(box.getByRole('button', { name: '收起' })).toHaveAttribute('aria-expanded', 'true');
  await expect.poll(async () => { const now = await size(); return now.shown >= now.full; }).toBe(true);
  await expect(box.getByRole('button', { name: '复制' })).toBeVisible();
});

test('removing a failed image keeps an existing @图2 bound to its original upload', async ({ page }) => {
  await app(page);
  await page.setViewportSize({ width: 350, height: 760 });
  await page.route('**/api/agent/uploads', route => {
    const body = route.request().postDataBuffer()!;
    if (body.includes('first.png')) return route.fulfill({ status: 400, json: { detail: '首图上传失败' } });
    return route.fulfill({ json: { id: body.includes('second.png') ? 'b' : 'c', mediaType: 'image' } });
  });
  await page.goto('/#/create');
  await page.getByRole('tab', { name: '全能参考', exact: true }).click();
  await page.locator('.single-composer input[type=file]').first().setInputFiles(
    ['first.png', 'second.png', 'third.png'].map(name => ({ name, mimeType: 'image/png', buffer: png })),
  );
  await expect(page.getByRole('textbox', { name: 'second.png的名称' })).toHaveAttribute('placeholder', '图2');
  const prompt = page.getByRole('textbox', { name: '全能参考提示词' });
  await prompt.fill('@图2 走进画面');
  await page.locator('.single-submit-button').click();
  await expect(page.getByRole('button', { name: '重试', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '移除first.png' }).click();
  const submitted = page.waitForRequest(r => r.method() === 'POST' && r.url().endsWith('/api/agent/runs'));
  await page.locator('.single-submit-button').click();
  const payload = (await submitted).postDataJSON();
  expect(payload.imageIds).toEqual(['b', 'c']);
  expect(payload.imageIds[payload.imageRoles.indexOf('图2')]).toBe('b');
  expect(payload.idea).toBe('@图2 走进画面');
});

test('a phone refuses to remove a mentioned upload without rewriting the prompt', async ({ page }) => {
  await app(page);
  await page.setViewportSize({ width: 350, height: 760 });
  await page.route('**/api/agent/uploads', route => route.request().postDataBuffer()!.includes('second.png')
    ? route.fulfill({ status: 400, json: { detail: '上传失败' } })
    : route.fulfill({ json: { id: 'a', mediaType: 'image' } }));
  await page.goto('/#/create');
  await page.getByRole('tab', { name: '全能参考', exact: true }).click();
  await page.locator('.single-composer input[type=file]').first().setInputFiles(
    ['first.png', 'second.png'].map(name => ({ name, mimeType: 'image/png', buffer: png })),
  );
  const prompt = page.getByRole('textbox', { name: '全能参考提示词' });
  const text = '@图2走向 @主角，灯光来自 @图20';
  await page.getByRole('textbox', { name: 'first.png的名称' }).fill('主角');
  await prompt.fill(text);
  await page.locator('.single-submit-button').click();
  await expect(page.getByRole('button', { name: '重试', exact: true })).toBeVisible();
  for (const [file, role] of [['second', '图2'], ['first', '主角']]) {
    const remove = page.getByRole('button', { name: '移除' + file + '.png' });
    await remove.click();
    await expect(page.getByText('请先修改提示词中的 @' + role, { exact: false }).first()).toBeVisible();
    await expect(remove).toBeVisible();
    await expect(prompt).toHaveValue(text);
  }
  await prompt.fill('@图20 在 @视频2 中');
  await page.getByRole('button', { name: '移除second.png' }).click();
  await page.getByRole('button', { name: '移除first.png' }).click();
  await expect(page.locator('.single-reference-item')).toHaveCount(0);
  await expect(prompt).toHaveValue('@图20 在 @视频2 中');
});

test('mixed media keep role bindings across reordering, undo and page restoration', async ({ page }) => {
  await app(page);
  await page.setViewportSize({ width: 350, height: 760 });
  await page.route('**/api/agent/uploads', route => {
    const body = route.request().postDataBuffer()!;
    const id = body.includes('background.mp4') ? 'v' : body.includes('actor.png') ? 'b' : 'a';
    return route.fulfill({ json: { id, mediaType: id === 'v' ? 'video' : 'image', durationSeconds: id === 'v' ? 3 : null } });
  });
  await page.goto('/#/create');
  const choose = (name: string) => page.getByRole('tab', { name, exact: true }).click();
  const role = (file: string) => page.getByRole('textbox', { name: file + '.png的名称' });
  const prompt = page.getByRole('textbox', { name: '全能参考提示词' });
  const text = '@图2 走向 @同伴，运镜参考 @视频1';
  await choose('全能参考');
  await page.locator('.single-composer input[type=file]').first().setInputFiles(
    ['other.png', 'actor.png'].map(name => ({ name, mimeType: 'image/png', buffer: png })),
  );
  await role('other').fill('同伴');
  await prompt.fill(text);
  await choose('首尾帧');
  await page.getByRole('button', { name: '将actor.png前移' }).click();
  await choose('全能参考');
  await expect(role('actor')).toHaveValue('图2');
  await page.locator('.single-composer input[type=file][accept*="video"]').first()
    .setInputFiles({ name: 'background.mp4', mimeType: 'video/mp4', buffer: Buffer.from('synthetic-mp4') });
  const removeVideo = page.getByRole('button', { name: '移除background.mp4' });
  await removeVideo.click();
  await expect(page.getByText('请先修改提示词中的 @视频1', { exact: false }).first()).toBeVisible();
  await page.locator('.single-composer-clear').click();
  await page.getByRole('button', { name: '撤销清空' }).click();
  await expect(prompt).toHaveValue(text);
  await expect.poll(() => page.evaluate(() => {
    const draft = JSON.parse(localStorage.getItem('dreamina-draft-v1:browser-user') || 'null')?.draft;
    return draft?.references.map((item: { name: string }) => item.name);
  })).toEqual(['actor.png', 'other.png', 'background.mp4']);
  await page.reload();
  await expect(prompt).toHaveValue(text);
  await expect(role('actor')).toHaveValue('图2');
  await expect(role('other')).toHaveValue('同伴');
  await expect(removeVideo).toBeVisible();
  const submitted = page.waitForRequest(r => r.method() === 'POST' && r.url().endsWith('/api/agent/runs'));
  await page.locator('.single-submit-button').click();
  expect((await submitted).postDataJSON()).toMatchObject({
    imageIds: ['b', 'a'], imageRoles: ['图2', '同伴'], videoIds: ['v'], idea: text,
  });
});

test('multimodal reference images can submit without typing names, defaulting to asset library name or 图N', async ({ page }) => {
  await app(page);
  const libraryAsset = {
    id: 'asset-zhao', name: '小照.png', mediaType: 'image', size: png.length, createdAt: 1, category: 'character',
  };
  const submissions: Array<{ imageRoles: string[]; imageIds: string[] }> = [];
  await page.route('**/api/agent/assets', (route) => route.fulfill({ json: [libraryAsset] }));
  await page.route('**/api/agent/uploads/asset-zhao**', (route) => (
    route.request().method() === 'HEAD'
      ? route.fulfill({ status: 200, body: '' })
      : route.fulfill({ status: 200, contentType: 'image/png', body: png })
  ));
  await page.route('**/api/agent/runs', async (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON();
      submissions.push({ imageRoles: body.imageRoles, imageIds: body.imageIds });
      return route.fulfill({
        json: { ...body, id: `run-${submissions.length}`, status: 'queued', stage: 'queued', progress: 0, createdAt: 1, updatedAt: 1, scenes: [] },
      });
    }
    return route.fallback();
  });

  await page.goto('/#/create');
  // Add a library asset while in 图生视频 (where roleName starts empty), then switch to 全能参考.
  await page.getByRole('tab', { name: '图生视频', exact: true }).click();
  await page.getByRole('button', { name: '打开资产库' }).click();
  await page.getByRole('button', { name: '将 小照.png 用作创作台参考图' }).click();
  await page.getByRole('tab', { name: '全能参考', exact: true }).click();

  // Upload a second local image without filling in its name.
  await page.locator('.single-composer input[type=file]').first().setInputFiles({
    name: 'IMG_001.png', mimeType: 'image/png', buffer: png,
  });

  const libInput = page.getByRole('textbox', { name: '小照.png的名称' });
  const localInput = page.getByRole('textbox', { name: 'IMG_001.png的名称' });
  await expect(libInput).toHaveValue('');
  await expect(libInput).toHaveAttribute('placeholder', '小照');
  await expect(localInput).toHaveValue('');
  await expect(localInput).toHaveAttribute('placeholder', '图2');

  // Typing @ offers the resolved default names immediately.
  const prompt = page.getByRole('textbox', { name: '全能参考提示词' });
  await prompt.fill('@');
  const menu = page.getByRole('listbox', { name: '选择参考图' });
  await expect(menu.getByRole('option', { name: /@小照/ })).toBeVisible();
  await expect(menu.getByRole('option', { name: /@图2/ })).toBeVisible();
  await prompt.fill('让 @小照 和 @图2 在海边散步');

  await page.getByRole('button', { name: '生成', exact: true }).click();
  await expect.poll(() => submissions.length).toBe(1);
  expect(submissions[0].imageRoles).toEqual(['小照', '图2']);
  expect(submissions[0].imageIds).toEqual(['asset-zhao', 'uploaded-1']);
});
