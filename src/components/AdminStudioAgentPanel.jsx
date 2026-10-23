import { useEffect, useState } from 'react';
import { AlertTriangle, Bot, Check, Loader2, PlugZap, Save, Trash2 } from 'lucide-react';
import { apiRequest } from '../utils/api';
import '../styles/admin-billing.css';
import '../styles/admin-studio-agent.css';

const EMPTY_FORM = {
  enabled: false,
  deepseekApiKey: '',
  deepseekBaseUrl: 'https://api.deepseek.com',
  deepseekModel: 'deepseek-v4-flash',
  reasoningEffort: 'off',
};

const REASONING_OPTIONS = [
  { value: 'off', label: '关闭（最快，费用最低）' },
  { value: 'low', label: '低' },
  { value: 'high', label: '高（方案更周到）' },
  { value: 'max', label: '最高（最慢，费用最高）' },
];

const KEY_SOURCE_LABELS = {
  admin: '后台配置',
  environment: '服务器环境变量',
  none: '未配置',
};

function formFromConfig(config) {
  return {
    enabled: Boolean(config.enabled),
    deepseekApiKey: '',
    deepseekBaseUrl: config.deepseekBaseUrl || EMPTY_FORM.deepseekBaseUrl,
    deepseekModel: config.deepseekModel || EMPTY_FORM.deepseekModel,
    reasoningEffort: config.reasoningEffort || EMPTY_FORM.reasoningEffort,
  };
}

/** Admin form for the AI assistant's DeepSeek connection. The API key is write-only. */
export default function AdminStudioAgentPanel({ auth }) {
  const [config, setConfig] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [action, setAction] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    apiRequest('/admin/studio-agent/config', { authToken: auth?.token })
      .then((loaded) => {
        if (cancelled) return;
        setConfig(loaded);
        setForm(formFromConfig(loaded));
      })
      .catch((requestError) => {
        if (!cancelled) setError(requestError.message);
      });
    return () => {
      cancelled = true;
    };
  }, [auth?.token]);

  function updateForm(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
  }

  async function save({ clearApiKey = false } = {}) {
    setAction(clearApiKey ? 'clear' : 'save');
    setMessage('');
    setError('');
    try {
      const saved = await apiRequest('/admin/studio-agent/config', {
        method: 'PUT',
        authToken: auth?.token,
        body: JSON.stringify({
          enabled: form.enabled,
          deepseekApiKey: clearApiKey ? null : form.deepseekApiKey.trim() || null,
          clearApiKey,
          deepseekBaseUrl: form.deepseekBaseUrl.trim(),
          deepseekModel: form.deepseekModel.trim(),
          reasoningEffort: form.reasoningEffort,
        }),
      });
      setConfig(saved);
      setForm(formFromConfig(saved));
      setMessage(clearApiKey ? '已清除后台保存的 API Key' : '配置已验证并保存，立即生效');
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setAction('');
    }
  }

  async function testConnection() {
    setAction('test');
    setMessage('');
    setError('');
    try {
      const result = await apiRequest('/admin/studio-agent/config/test', {
        method: 'POST',
        authToken: auth?.token,
      });
      if (result.ok) {
        setMessage(`连接正常，模型 ${result.model} 可用`);
      } else {
        setError(`连接正常，但模型 ${result.model} 不可用。可用模型：${result.models.join('、')}`);
      }
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setAction('');
    }
  }

  const busy = Boolean(action);
  const keyPlaceholder = config?.apiKeySet
    ? `已配置${config.apiKeyHint ? `（末四位 ${config.apiKeyHint}）` : ''}，留空保持不变`
    : 'sk-...';

  return (
    <section className="admin-notification-config studio-agent-config">
      <div className="admin-billing-subhead">
        <div>
          <span>创作台 AI 助手</span>
          <strong>AI 导演 · DeepSeek</strong>
        </div>
        <Bot size={18} />
      </div>

      {config ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            save();
          }}
        >
          <label className="admin-notification-toggle">
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={(event) => updateForm('enabled', event.target.checked)}
            />
            <span aria-hidden="true" />
            <strong>在创作台开放 AI 导演</strong>
          </label>
          <label>
            <span>DeepSeek API Key</span>
            <input
              type="password"
              value={form.deepseekApiKey}
              onChange={(event) => updateForm('deepseekApiKey', event.target.value)}
              placeholder={keyPlaceholder}
              maxLength="512"
              autoComplete="new-password"
              spellCheck="false"
            />
          </label>
          <label>
            <span>接口地址</span>
            <input
              type="text"
              value={form.deepseekBaseUrl}
              onChange={(event) => updateForm('deepseekBaseUrl', event.target.value)}
              placeholder="https://api.deepseek.com"
              maxLength="300"
              autoComplete="off"
              spellCheck="false"
            />
          </label>
          <label>
            <span>模型</span>
            <input
              type="text"
              value={form.deepseekModel}
              onChange={(event) => updateForm('deepseekModel', event.target.value)}
              placeholder="deepseek-v4-flash"
              maxLength="80"
              autoComplete="off"
              spellCheck="false"
            />
          </label>
          <label>
            <span>思考档位</span>
            <select
              value={form.reasoningEffort}
              onChange={(event) => updateForm('reasoningEffort', event.target.value)}
            >
              {REASONING_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
          </label>
          <p className="studio-agent-config-note">
            思考档位越高，AI 导演拆分镜、写提示词越周到，但回复更慢、DeepSeek 费用更高；修改档位不需要重新验证密钥。
          </p>
          <p className="studio-agent-config-note">
            当前密钥来源：{KEY_SOURCE_LABELS[config.apiKeySource] || '未配置'}。
            保存时会先用该密钥向 DeepSeek 验证，验证通过才会生效；密钥保存后不会再显示。
          </p>
          <div className="admin-notification-actions">
            <button className="primary-button" disabled={busy} type="submit">
              {action === 'save' ? <Loader2 className="spin" size={16} /> : <Save size={16} />}
              {action === 'save' ? '正在验证' : '保存配置'}
            </button>
            <button
              className="secondary-link-button"
              disabled={busy || !config.apiKeySet}
              onClick={testConnection}
              type="button"
            >
              {action === 'test' ? <Loader2 className="spin" size={16} /> : <PlugZap size={16} />}
              {action === 'test' ? '正在测试' : '测试连接'}
            </button>
            {config.apiKeySource === 'admin' ? (
              <button
                className="secondary-link-button"
                disabled={busy}
                onClick={() => save({ clearApiKey: true })}
                type="button"
              >
                {action === 'clear' ? <Loader2 className="spin" size={16} /> : <Trash2 size={16} />}
                清除密钥
              </button>
            ) : null}
            <em className={config.enabled ? 'enabled' : ''}>{config.enabled ? '已开放' : '未开放'}</em>
          </div>
        </form>
      ) : (
        !error ? <p className="studio-agent-config-note">正在读取 AI 导演配置...</p> : null
      )}

      {error ? <div className="admin-billing-message error" role="alert"><AlertTriangle size={16} />{error}</div> : null}
      {message ? <div className="admin-billing-message success" role="status"><Check size={16} />{message}</div> : null}
    </section>
  );
}
