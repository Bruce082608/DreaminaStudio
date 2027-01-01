// Older bridges only forward the Markdown copy of a Codex async question.
// Offer choices only for a final, explicit question followed by a short list.
// These are ordinary replies, never permission actions or inferred approval.
export function textQuestion(items) {
  const last = items.findLast((item) => ['assistant', 'user', 'question', 'error'].includes(item.type));
  if (last?.type !== 'assistant' || !last.text || last.text.length > 4000 || last.text.includes('```')) return null;
  const lines = last.text.trim().split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const labels = lines.slice(1).map((line) => /^(?:[-*+•]|\d+[.)、])\s+(.+)$/.exec(line)?.[1]);
  if (!/[？?]/.test(lines[0]) || labels.length < 2 || labels.length > 8 || labels.some((label) => !label)
    || new Set(labels).size !== labels.length) return null;
  return {
    id: 'text-' + last.id, state: 'text', message: lines[0], copyId: last.id,
    fields: [{ key: 'choice', title: lines[0], type: 'string', required: true,
      options: labels.map((label) => ({ label, value: label })) }],
  };
}

export function questionCopies(items, questions) {
  const copies = new Set();
  const normalized = (s) => s.replace(/^\s*(?:[-*+•]|\d+[.)、])\s+/gm, '').replace(/\s+/g, '');
  for (const question of questions) {
    if (question.copyId) { copies.add(question.copyId); continue; }
    if (!question.async) continue;
    const fields = question.fields.filter((field) => !field.noteFor);
    const body = fields.flatMap((field) => [field.title, ...field.options.map((option) => option.label)
      .filter((label) => label !== 'None of the above')]).join('\n');
    const index = items.indexOf(question);
    for (let i = index - 1; i >= 0; i--) {
      if (items[i].type === 'user') break;
      if (items[i].type !== 'assistant') continue;
      if (normalized(items[i].text) === normalized(body)) copies.add(items[i].id);
      break;
    }
  }
  return copies;
}

export function answerText(question, answers) {
  const main = question.fields.filter((field) => !field.noteFor);
  return main.flatMap((field) => {
    const value = answers?.[field.key];
    const companion = question.fields.find((entry) => entry.noteFor === field.key);
    const note = companion && answers?.[companion.key];
    const selection = value == null || (value === 'None of the above' && note) ? '' : [].concat(value).map((v) => typeof v === 'boolean' ? (v ? '是' : '否')
      : field.options.find((o) => o.value === v)?.label ?? v).join('、');
    const response = [selection, note].filter(Boolean).join('\n');
    if (!response) return [];
    const title = main.length === 1
      && !question.message.startsWith('Codex needs your input') ? question.message : field.title;
    return [`「${title}」${response}`];
  }).join('\n');
}

export function formValues(fields, values) {
  const answers = Object.create(null);
  for (const field of fields) {
    let value = values[field.key];
    if (typeof value === 'string' && !field.options.length) value = value.trim();
    const note = fields.find((entry) => entry.noteFor === field.key);
    if (!value && note && values[note.key]?.trim() && field.options.some((o) => o.value === 'None of the above')) {
      value = 'None of the above';
    }
    if (value == null || value === '' || (Array.isArray(value) && !value.length)) {
      if (field.required) return null;
      continue;
    }
    answers[field.key] = ['integer', 'number'].includes(field.type) ? Number(value) : value;
  }
  return fields.length && !Object.keys(answers).length ? null : answers;
}
