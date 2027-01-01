import assert from 'node:assert/strict';
import test from 'node:test';
import { groupConversations, shortTitle } from './conversationFolders.js';

test('long titles keep their first characters and never split an emoji', () => {
  assert.equal(shortTitle('现在你用预设，做一个1分钟的小剧场视频'), '现在你用预设，做一个…');
  assert.equal(shortTitle('你好'), '你好');
  assert.equal(shortTitle('Long chat about a film'), 'Long chat about a fi…');
  assert.equal(shortTitle('  多行\n标题  '), '多行 标题');
  assert.equal(shortTitle('😀😀😀', 2), '😀😀…');
  assert.equal(shortTitle(null), '');
});

test('every conversation appears once, under its folder or 未归档', () => {
  const folders = [{ key: 'folder:a', name: '短剧' }, { key: 'folder:b', name: '广告' }, { key: 'folder:unfiled', name: '未归档', system: true }];
  const groups = groupConversations([
    { id: '1', folderKey: 'folder:a', folderName: '短剧' }, { id: '2', folderKey: 'folder:unfiled' }, { id: '3' },
    { id: '4', folderKey: 'folder:gone', folderName: '已删除的' },
  ], folders);
  assert.deepEqual(groups.map(({ name, conversations }) => [name, conversations.map(({ id }) => id)]),
    [['短剧', ['1']], ['广告', []], ['未归档', ['2', '3', '4']]]);
  assert.deepEqual(groupConversations([{ id: '1' }, { id: '2', folderKey: 'folder:a', folderName: '短剧' }])
    .map(({ name, conversations }) => [name, conversations.length]), [['短剧', 1], ['未归档', 1]]);
  assert.deepEqual(groupConversations([], folders).map(({ name }) => name), ['短剧', '广告']);
});
