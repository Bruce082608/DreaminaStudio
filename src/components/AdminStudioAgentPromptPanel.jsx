import { useEffect, useState } from 'react';
import { AlertTriangle, Check, FileText, Loader2, RotateCcw, Save, Undo2 } from 'lucide-react';
import { apiRequest } from '../utils/api';
import { formatDate } from '../utils/formatters';
import '../styles/admin-billing.css';
import '../styles/admin-studio-agent.css';

const PATH = '/admin/studio-agent/instructions';
const MIN_LENGTH = 20;
const MAX_LENGTH = 40000;

/** Admin editor for the AI 导演's system prompt; an empty override means the built-in default. */
export default function AdminStudioAgentPromptPanel({ auth }) {
  const [prompt, setPrompt] = useState(null);
  const [draft, setDraft] = useState('');
  const [action, setAction] = useState('');
  const [confirmingReset, setConfirmingReset] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    apiRequest(PATH, { authToken: auth?.token })
      .then((loaded) => {
        if (cancelled) return;
        setPrompt(loaded);
        setDraft(loaded.instructions);
      })
      .catch((requestError) => {
        if (!cancelled) setError(requestError.message);
      });
    return () => {
      cancelled = true;
    };
  }, [auth?.token]);

  async function send(kind, options) {
    setAction(kind);
    setMessage('');
    setError('');
    try {
      const saved = await apiRequest(PATH, { authToken: auth?.token, ...options });
      setPrompt(saved);
      setDraft(saved.instructions);
      return saved;
    } catch (requestError) {
      setError(requestError.message);
      return null;
    } finally {
      setAction('');
      setConfirmingReset(false);
    }
  }

  async function save() {
    const saved = await send('save', { method: 'PUT', body: JSON.stringify({ instructions: draft }) });
    if (saved) setMessage(saved.isCustom ? '提示词已保存，AI 导演的下一条回复起生效' : '内容与默认提示词相同，已改回使用默认');
  }

  async function reset() {
    if (!confirmingReset) {
      setConfirmingReset(true);
      return;
    }
    const saved = await send('reset', { method: 'DELETE' });
    if (saved) setMessage('已恢复默认提示词');
  }

  const busy = Boolean(action);
  const trimmed = draft.trim();
  const dirty = prompt ? trimmed !== prompt.instructions : false;
  const tooShort = trimmed.length < MIN_LENGTH;
  const tooLong = draft.length > MAX_LENGTH;

  return (
    <section className="admin-notification-config studio-agent-config studio-agent-prompt">
      <div className="admin-billing-subhead">
        <div>
          <span>创作台 AI 助手</span>
          <strong>AI 导演 · 系统提示词</strong>
        </div>
        <FileText size={18} />
      </div>

      {prompt ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            save();
          }}
        >
          <div className="studio-agent-prompt-status">
            <em className={prompt.isCustom ? 'enabled' : ''}>{prompt.isCustom ? '已自定义' : '使用默认'}</em>
            {prompt.isCustom && prompt.updatedAt ? <span>最后保存 {formatDate(prompt.updatedAt)}</span> : null}
            {dirty ? <span className="studio-agent-prompt-dirty">有未保存的修改</span> : null}
          </div>

          {prompt.defaultChangedSinceSave ? (
            <div className="admin-billing-message error" role="note">
              <AlertTriangle size={16} />
              网站更新后内置的默认提示词有了变化，当前的自定义版本可能缺少新规则。可以先「恢复默认」查看新版，再重新修改。
            </div>
          ) : null}

          <label className="studio-agent-prompt-field">
            <span>提示词内容</span>
            <textarea
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              rows={22}
              maxLength={MAX_LENGTH}
              spellCheck="false"
              aria-describedby="studio-agent-prompt-help"
            />
            <small className={tooLong || (dirty && tooShort) ? 'invalid' : ''}>
              {draft.length.toLocaleString()} / {MAX_LENGTH.toLocaleString()} 字
            </small>
          </label>

          <p className="studio-agent-config-note" id="studio-agent-prompt-help">
            保存后从 AI 导演的下一条回复开始生效，包括生成后的自动跟进；进行中的那条回复不受影响。
            请保留 get_studio_options、propose_production_plan、retry_shot 等工具名称和「〔生成进度〕」等说明，否则导演可能不会调用工具。
            积分价格、镜头数量、自动重试次数、提示词中禁止引用其他镜头等限制由系统强制执行，只改提示词不会改变它们。
          </p>

          <div className="admin-notification-actions">
            <button className="primary-button" disabled={busy || !dirty || tooShort || tooLong} type="submit">
              {action === 'save' ? <Loader2 className="spin" size={16} /> : <Save size={16} />}
              {action === 'save' ? '正在保存' : '保存提示词'}
            </button>
            <button
              className="secondary-link-button"
              disabled={busy || !dirty}
              onClick={() => {
                setDraft(prompt.instructions);
                setMessage('');
                setError('');
              }}
              type="button"
            >
              <Undo2 size={16} />
              撤销修改
            </button>
            {prompt.isCustom ? (
              <button
                className={`secondary-link-button${confirmingReset ? ' is-confirming' : ''}`}
                disabled={busy}
                onBlur={() => setConfirmingReset(false)}
                onClick={reset}
                type="button"
              >
                {action === 'reset' ? <Loader2 className="spin" size={16} /> : <RotateCcw size={16} />}
                {confirmingReset ? '再点一次确认恢复默认' : '恢复默认'}
              </button>
            ) : null}
          </div>
        </form>
      ) : (
        !error ? <p className="studio-agent-config-note">正在读取系统提示词...</p> : null
      )}

      {error ? <div className="admin-billing-message error" role="alert"><AlertTriangle size={16} />{error}</div> : null}
      {message ? <div className="admin-billing-message success" role="status"><Check size={16} />{message}</div> : null}
    </section>
  );
}
