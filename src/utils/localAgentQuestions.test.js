import assert from 'node:assert/strict';
import test from 'node:test';
import { answerText, formValues, questionCopies, textQuestion } from './localAgentQuestions.js';

const title = '你希望这次做到哪一步？试做会消耗积分。';
const message = { id: 'a', type: 'assistant', text: title + '\n\n- 只给分镜\n- 先核对报价' };
const options = ['只给分镜', '先核对报价', 'None of the above'].map((label) => ({ label, value: label }));
const question = { id: 'q', type: 'question', async: true, message: title, fields: [
  { key: 'question_0', type: 'string', title, options, required: true },
  { key: 'question_0_note', type: 'string', title: 'Other', noteFor: 'question_0', options: [] },
] };

test('an async question hides its exact text copy without dropping unrelated content or history', () => {
  const items = [message, { id: 'tool', type: 'tool' }, question];
  assert.deepEqual([...questionCopies(items, [question])], ['a']);
  assert.equal(questionCopies([{ ...message, text: '额外说明\n' + message.text }, question], [question]).size, 0);
  assert.equal(questionCopies([message, { type: 'user' }, question], [question]).size, 0);
  assert.equal(textQuestion(items), null);
  assert.equal(textQuestion([message]).fields[0].options.length, 2);
  assert.equal(textQuestion([message, { type: 'user' }]), null);
  assert.equal(textQuestion([{ ...message, text: '工作计划\n- 第一步\n- 第二步' }]), null);
});

test('Codex custom answers and notes use the original field identifiers, with no default reply', () => {
  assert.equal(formValues(question.fields, {}), null);
  const typed = formValues(question.fields, { question_0_note: ' 只要字幕 ' });
  assert.deepEqual({ ...typed }, { question_0: 'None of the above', question_0_note: '只要字幕' });
  assert.equal(answerText(question, typed), `「${title}」只要字幕`);
  const selected = formValues(question.fields, { question_0: '只给分镜', question_0_note: '不扣积分' });
  assert.equal(answerText(question, selected), `「${title}」只给分镜\n不扣积分`);
});

test('multi-select, zero and false survive serialization, without choosing other optional fields', () => {
  const fields = [
    { key: 'places', type: 'array', options: [{ value: 'city', label: '城市' }] },
    { key: 'cost', type: 'number', options: [] },
    { key: 'approved', type: 'boolean', options: [] },
    { key: 'note', type: 'string', options: [] },
  ];
  assert.deepEqual({ ...formValues(fields, { places: ['city'], cost: '0', approved: false, note: '' }) },
    { places: ['city'], cost: 0, approved: false });
});
