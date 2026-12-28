import assert from 'node:assert/strict';
import test from 'node:test';
import { clipTimeline, planClips, planHeading, planReferences, shotRanges } from './studioPlan.js';

test('plan cover separates the short title from the genre and skips production history', () => {
  const view = {
    title: '《小雨天》1 分钟都市短剧（重制版）',
    summary: '原方案审核失败后重试了 30 次。16:9，720p，全能参考。两位老友在车站意外重逢。镜头围绕纸伞展开。',
  };
  assert.deepEqual(planHeading(view), { name: '小雨天', category: '都市短剧', pitch: '两位老友在车站意外重逢。' });
  assert.equal(planHeading({ title: '预告短片', summary: '模型为 Seedance，预计 90 积分。' }).pitch, undefined);
  assert.equal(planHeading({ title: '秋日午后' }).name, '秋日午后');
});

test('time ranges follow storyboard order, not internal shot indexes, and require complete timing', () => {
  const list = [30, 15, 25].map((duration, index) => ({ duration, index: 5 - index, mediaType: 'video' }));
  assert.deepEqual(shotRanges(list), ['00:00 – 00:30', '00:30 – 00:45', '00:45 – 01:10']);
  assert.deepEqual(shotRanges([...list, { mediaType: 'video' }]), []);
  assert.deepEqual(shotRanges([...list, { mediaType: 'image', duration: 3 }]), []);
});

test('the material list counts repeated inputs once and retains their per-shot role names', () => {
  const photo = { id: 'a', name: '白猫', role: '主角' };
  const generated = [{ generatedReferenceId: 'b', references: [{ id: 'v', mediaType: 'video' }] }];
  const shots = [
    { references: [photo, { id: 'b', pending: true }] },
    { references: [{ ...photo, role: '猫' }, { id: 'b' }, photo] },
  ];
  assert.deepEqual(planReferences(shots, generated), [
    { ...photo, roles: ['主角', '猫'] }, { id: 'v', mediaType: 'video', roles: [] },
  ]);
  assert.equal(photo.roles, undefined);
});

test('preview uses the adopted video, never another take or a rejected shot', () => {
  const shot = {
    index: 5, mediaType: 'video', state: 'succeeded', preferredRunId: 'chosen', title: '桥头', duration: 8,
    run: { id: 'latest', status: 'completed', finalVideoUrl: '/latest.mp4' },
    takes: [
      { id: 'still', kind: 'frame', url: '/still.png' },
      { id: 'latest', kind: 'video', url: '/latest.mp4' },
      { id: 'chosen', kind: 'video', url: '/chosen.mp4' },
    ],
  };
  assert.deepEqual(planClips([
    { ...shot, mediaType: 'image' }, shot,
    ...['reviewing', 'review_rejected', 'failed', 'generating'].map(state => ({ ...shot, preferredRunId: null, state })),
  ]), [{ id: 'chosen', number: 2, index: 5, title: '桥头', duration: 8, url: '/chosen.mp4' }]);
  assert.equal(planClips([{ ...shot, takes: [] }])[0].url, '');
  assert.equal(planClips([{ ...shot, preferredRunId: null, takes: [] }])[0].url, '/latest.mp4');
});

test('playback uses reported lengths when known and keeps missing URLs resolvable by run ID', () => {
  const clips = planClips([5, 10, 15].map((duration, index) => ({
    index, duration, mediaType: 'video', run: { id: 'run-' + index, status: 'completed' },
  })));
  assert.equal(clips[1].id, 'run-1');
  assert.equal(clips[1].url, '');
  assert.deepEqual(clipTimeline(clips), { starts: [0, 5, 15], total: 30 });
  assert.deepEqual(clipTimeline(clips, { 'run-0': 4.5, 'run-2': 16 }), { starts: [0, 4.5, 14.5], total: 30.5 });
});
