import assert from 'node:assert/strict';
import test from 'node:test';
import 'fake-indexeddb/auto';
import { clearUserDrafts, defaultDraft, normalizeDraft, persistTextFallback, readDraft, saveDraft } from './draftStorage';
const storage = new Map<string,string>();
Object.defineProperty(globalThis, 'localStorage', {
  value: {
    get length() { return storage.size; },
    key: (index: number) => Array.from(storage.keys())[index] ?? null,
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value),
    removeItem: (key: string) => storage.delete(key),
  },
  configurable: true,
});

test('draft stores parameters and local media per user with owned URLs removed', async () => {
  const draft=defaultDraft();
  draft.idea='中文创意'; draft.selectedModel='seedance2.5'; draft.customWidth='1024';
  draft.references=[{id:'local-1',name:'image.png',roleName:'角色',mediaKind:'image',file:new File(['original bytes'],'image.png',{type:'image/png'}),url:'blob:transient',uploadId:'',uploadKey:'stable-key'}];
  await saveDraft('draft-a',draft,1);
  await saveDraft('draft-b',{...defaultDraft(),idea:'另一个用户'},2);
  const restored=await readDraft('draft-a');
  assert.equal(restored?.draft.idea,'中文创意');
  assert.equal(restored?.draft.references[0].url,'');
  assert.equal(await restored?.draft.references[0].file?.text(),'original bytes');
  assert.equal(restored?.draft.references[0].uploadKey,'stable-key');
  assert.equal((await readDraft('draft-b'))?.draft.idea,'另一个用户');
});
test('newer emergency text save reuses previously persisted binary material',async()=>{
  const initial=defaultDraft();
  initial.references=[{id:'retained',name:'a.png',roleName:'',mediaKind:'image',file:new File(['file'],'a.png'),url:'',uploadId:''}];
  await saveDraft('fallback',initial,10);
  persistTextFallback('fallback',{...initial,idea:'new text'},20);
  const result=await readDraft('fallback');
  assert.equal(result?.draft.idea,'new text');
  assert.equal(await result?.draft.references[0].file?.text(),'file');
  await saveDraft('fallback',initial,15);
  assert.equal((await readDraft('fallback'))?.draft.idea,'new text');
});
test('reset replaces old materials, malformed records do not break composer',async()=>{
  await saveDraft('reset',{...defaultDraft(),idea:'old'},1);
  await saveDraft('reset',defaultDraft(),2);
  assert.equal((await readDraft('reset'))?.draft.idea,'');
  assert.equal(normalizeDraft({taskType:'bad',idea:'wrong'}),null);
  assert.equal(normalizeDraft({...defaultDraft(),draftDuration:'bad'}),null);
  storage.set('dreamina-draft-v1:broken','{broken');
  assert.equal(await readDraft('broken'),null);
});

test('older asynchronous saves cannot overwrite a newer binary draft',async()=>{
  await saveDraft('ordered',{...defaultDraft(),idea:'newest'},100);
  await saveDraft('ordered',{...defaultDraft(),idea:'stale'},90);
  assert.equal((await readDraft('ordered'))?.draft.idea,'newest');
});

test('an old tab finishing an upload cannot roll back newer edits or delete their files', async () => {
  const material = { id: 'new', name: 'n.png', roleName: '', mediaKind: 'image' as const,
    file: new File(['fresh'], 'n.png'), url: '', uploadId: '' };
  const fresh = { ...defaultDraft(), idea: 'newer', references: [material] };
  const old = { ...defaultDraft(), idea: 'older', references: [{ ...material, id: 'old', uploadId: 'done' }] };
  await saveDraft('late', fresh, 20, 20);
  await saveDraft('late', old, 30, 10);
  persistTextFallback('late', old, 31, 10);
  const restored = await readDraft('late');
  assert.equal(restored?.draft.idea, 'newer');
  assert.equal(await restored?.draft.references[0].file?.text(), 'fresh');
  assert.equal(JSON.parse(storage.get('dreamina-draft-v1:late')!).draft.idea, 'newer');

  // A successful upload for the current edit still takes priority over older metadata.
  persistTextFallback('late', { ...fresh, references: [{ ...material, uploadId: 'new-id' }] }, 21, 20);
  const acknowledged = await readDraft('late');
  assert.equal(acknowledged?.draft.references[0].uploadId, 'new-id');
  assert.equal(await acknowledged?.draft.references[0].file?.text(), 'fresh');
});

test('signing out only removes that account’s draft and files, including a pending save', async () => {
  const reference = { id: 'file-1', name: 'file.png', roleName: '', mediaKind: 'image' as const,
    file: new File(['sample'], 'file.png'), url: '', uploadId: '' };
  const draft = { ...defaultDraft(), idea: '私有草稿', references: [reference] };
  await saveDraft('member', draft);
  await saveDraft('member-2', draft);
  const pending = saveDraft('member', draft);
  await clearUserDrafts('member');
  await pending;
  assert.equal(await readDraft('member'), null);
  assert.equal(await (await readDraft('member-2'))?.draft.references[0].file?.text(), 'sample');
  await saveDraft('member', { ...draft, references: [{ ...reference, file: null }] });
  assert.equal((await readDraft('member'))?.draft.references[0].file, null);
});

test('clearUserDrafts removes saved drafts while preserving theme and other keys', async () => {
  storage.set('dreamina_studio_theme', 'dark');
  const draft = defaultDraft();
  draft.idea = '待清理草稿';
  draft.references = [{
    id: 'ref-clear',
    name: 'pic.png',
    roleName: '',
    mediaKind: 'image',
    file: new File(['bytes'], 'pic.png', { type: 'image/png' }),
    url: '',
    uploadId: '',
    uploadKey: 'k-clear',
  }];
  await saveDraft('clear-user', draft, 500);
  assert.equal((await readDraft('clear-user'))?.draft.idea, '待清理草稿');

  await clearUserDrafts();

  assert.equal(await readDraft('clear-user'), null);
  assert.equal(storage.get('dreamina_studio_theme'), 'dark');
});
