import { useRef, useState } from 'react';
import { Check, ChevronDown, Loader2, MessageCircleQuestionMark } from 'lucide-react';
import { answerText, formValues } from '../utils/localAgentQuestions';

function AnswerField({ field, value, onChange, message, hasNote, disabled }) {
  const choices = field.type === 'boolean' ? [{ label: '是', value: true }, { label: '否', value: false }]
    : field.options.filter((option) => !hasNote || option.value !== 'None of the above');
  const multi = field.type === 'array';
  const number = field.type === 'number' || field.type === 'integer';
  const label = field.noteFor ? '其他回答或补充说明' : field.title;
  return (
    <fieldset disabled={disabled}>
      {label !== message && !field.noteFor ? <legend>{label}{multi ? '（可多选）' : ''}</legend> : null}
      {field.description && !field.noteFor && field.description !== message ? <p>{field.description}</p> : null}
      {choices.length ? (
        <div className="agent-clarification-options">
          {choices.map((option) => {
            const selected = multi ? value?.includes(option.value) : value === option.value;
            return (
              <button key={String(option.value)} className="agent-clarification-option" type="button"
                aria-pressed={Boolean(selected)} aria-disabled={disabled}
                onClick={() => {
                  if (multi) onChange(selected ? value.filter((item) => item !== option.value) : [...(value || []), option.value]);
                  else onChange(selected ? undefined : option.value);
                }}>
                <span className="agent-clarification-option-text">
                  <strong>{option.label}</strong>
                  {option.detail ? <small>{option.detail}</small> : null}
                </span>
                <span className="agent-clarification-mark" aria-hidden="true">{selected && <Check size={14} />}</span>
              </button>
            );
          })}
        </div>
      ) : number ? (
        <input type="number" min={field.min} max={field.max} step={field.type === 'integer' ? 1 : 'any'} aria-label={label}
          value={value ?? ''} onChange={(event) => onChange(event.target.value)} />
      ) : (
        <textarea rows={field.noteFor ? 1 : 2} minLength={field.min} maxLength={field.max ?? 12000} aria-label={label}
          placeholder={field.noteFor ? '其他回答或补充说明（可选）' : '输入回答'} value={value || ''} onChange={(event) => onChange(event.target.value)} />
      )}
    </fieldset>
  );
}

export default function LocalAgentQuestion({ item, onReply, disabled, count, queued }) {
  const [values, setValues] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [collapsed, setCollapsed] = useState(false);
  const submitted = useRef(false);
  const answers = formValues(item.fields, values);
  const title = item.fields.some((field) => field.title === item.message)
    || /^(Codex needs your input to continue|Please answer the following questions)\.?$/.test(item.message)
    || (item.async && item.fields.length) ? '' : item.message;
  const heading = item.state === 'text' ? '快捷回复' : item.state === 'followup' ? '可继续回答'
    : item.async ? 'Agent 向你提问' : '等待你回答';
  async function respond(action) {
    if (submitted.current || disabled || (action === 'accept' && !answers)) return;
    submitted.current = true;
    setBusy(true);
    setError('');
    try {
      await onReply(item, action, answers, answerText(item, answers));
    } catch (cause) {
      setError(cause.message);
      submitted.current = false;
      setBusy(false);
    }
  }
  return (
    <section className="agent-clarification local-agent-question" aria-label={heading}>
      <button type="button" className="local-question-toggle" aria-expanded={!collapsed} onClick={() => setCollapsed(!collapsed)}>
        <MessageCircleQuestionMark size={16} />
        {heading}{count > 1 ? ` · 还有 ${count - 1} 组` : ''}
        {item.async && item.state === 'pending' && <small>回答时任务会继续</small>}
        <ChevronDown size={14} />
      </button>
      {!collapsed && (
        <form onSubmit={(event) => { event.preventDefault(); respond('accept'); }}>
          <div className="local-question-fields">
            {title && <h3>{title}</h3>}
            {item.fields.map((field) => (
              <AnswerField key={field.key} field={field} value={values[field.key]} message={title} disabled={busy || disabled}
                hasNote={item.fields.some((entry) => entry.noteFor === field.key)}
                onChange={(value) => setValues((current) => ({ ...current, [field.key]: value }))} />
            ))}
          </div>
          {error && <p role="alert" className="agent-attach-error">{error}</p>}
          <footer>
            <button type="button" className="local-agent-link" disabled={busy || disabled} onClick={() => respond('decline')}>
              {item.state === 'pending' ? '拒绝回答' : '收起问题'}
            </button>
            <button type="submit" className="local-agent-primary" disabled={busy || disabled || !answers}>
              {busy && <Loader2 size={13} className="spin" />}
              {item.fields.length === 0 ? '确认' : queued ? '加入待发送' : item.state === 'followup' ? '作为新消息发送' : '提交回答'}
            </button>
          </footer>
        </form>
      )}
    </section>
  );
}
