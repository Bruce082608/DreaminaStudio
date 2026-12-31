import { useEffect, useState } from 'react';
import { AlertTriangle, Bot, Check, List, Loader2, PlugZap, Save, Trash2 } from 'lucide-react';
import { apiRequest } from '../utils/api';
import '../styles/admin-billing.css';
import '../styles/admin-studio-agent.css';

const PATH = '/admin/studio-agent/gateway';

export default function AdminStudioGatewayPanel({ auth }) {
  const token = auth?.token;
  const [config, setConfig] = useState(null);
  const [enabled, setEnabled] = useState(false);
  const [model, setModel] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [availableModels, setAvailableModels] = useState([]);
  const [action, setAction] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    apiRequest(PATH, { authToken: token, signal: controller.signal }).then((loaded) => {
      if (controller.signal.aborted) return;
      setConfig(loaded);
      setEnabled(loaded.enabled);
      setModel(loaded.model);
    }).catch((requestError) => {
      if (!controller.signal.aborted) setError(requestError.message);
    });
    return () => controller.abort();
  }, [token]);

  async function run(nextAction) {
    setAction(nextAction);
    setMessage('');
    setError('');
    try {
      if (nextAction === 'models') {
        setAvailableModels([]);
        const result = await apiRequest(PATH + '/models', {
          method: 'POST', authToken: token, body: JSON.stringify({ apiKey: apiKey.trim() }),
        });
        setAvailableModels(result.models);
        if (!result.models.length) setError('当前密钥的模型列表为空，请在服务商控制台核对所属分组。');
        return;
      }
      if (nextAction === 'test') {
        const result = await apiRequest(PATH + '/test', {
          method: 'POST',
          authToken: token,
          body: JSON.stringify({ model: model.trim(), apiKey: apiKey.trim() }),
        });
        setMessage(`模型 ${result.model} 已通过 ${result.protocol} 流式工具调用测试`);
        return;
      }
      const clearApiKey = nextAction === 'clear';
      const saved = await apiRequest(PATH, {
        method: 'PUT',
        authToken: token,
        body: JSON.stringify({
          enabled: !clearApiKey && enabled,
          model: clearApiKey ? config.model : model.trim(),
          apiKey: clearApiKey ? '' : apiKey.trim(),
          clearApiKey,
        }),
      });
      setConfig(saved);
      setEnabled(saved.enabled);
      setModel(saved.model);
      setApiKey('');
      setAvailableModels([]);
      setMessage(clearApiKey ? '已清除密钥并停用无审查模型' : '无审查模型配置已保存');
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setAction('');
    }
  }

  const busy = Boolean(action);
  const hasKey = Boolean(config?.apiKeySet || apiKey.trim());
  return (
    <section className="admin-notification-config studio-agent-config">
      <div className="admin-billing-subhead">
        <div>
          <span>模型连接</span>
          <strong>AI 导演 · 无审查</strong>
        </div>
        <Bot size={18} />
      </div>
      {config ? (
        <form onSubmit={(event) => { event.preventDefault(); run('save'); }}>
          <label className="admin-notification-toggle">
            <input type="checkbox" checked={enabled} disabled={busy} onChange={(event) => setEnabled(event.target.checked)} />
            <span aria-hidden="true" />
            <strong>向付费用户开放无审查模型</strong>
          </label>
          <label>
            <span>无审查模型 API Key</span>
            <input type="password" value={apiKey} disabled={busy} onChange={(event) => {
              setApiKey(event.target.value);
              setAvailableModels([]);
              setMessage('');
              setError('');
            }}
              placeholder={config.apiKeySet ? '已配置，留空保持原密钥' : '输入网关 API Key'} maxLength={512} autoComplete="new-password" />
          </label>
          <label>
            <span>无审查模型 ID</span>
            <input type="text" value={model} disabled={busy} onChange={(event) => setModel(event.target.value)}
              placeholder="填写模型 ID" required={enabled || hasKey} maxLength={160} autoComplete="off" spellCheck={false} />
          </label>
          {availableModels.length ? (
            <label>
              <span>当前密钥可用的模型</span>
              <select value={availableModels.includes(model.trim()) ? model.trim() : ''} disabled={busy}
                onChange={(event) => { setModel(event.target.value); setMessage(''); setError(''); }}>
                <option value="" disabled>选择模型 ID</option>
                {availableModels.map((id) => <option key={id} value={id}>{id}</option>)}
              </select>
            </label>
          ) : null}
          <p className="studio-agent-config-note">
            网关 {config.baseUrl}。保存新连接时会自动验证并选择兼容的接口。
            {config.protocol ? `已保存接口为 ${config.protocol}。` : ''}
            配置后管理员无需充值即可使用。开启上方开关后，充值过 Plus、Pro 或 Max 的用户也可使用。
          </p>
          <div className="admin-notification-actions">
            <button className="primary-button" disabled={busy} type="submit">
              {action === 'save' ? <Loader2 className="spin" size={16} /> : <Save size={16} />}
              {action === 'save' ? '正在保存' : '保存配置'}
            </button>
            <button className="secondary-link-button" type="button" disabled={busy || !hasKey}
              onClick={() => run('models')}>
              {action === 'models' ? <Loader2 className="spin" size={16} /> : <List size={16} />}
              读取可用模型
            </button>
            <button className="secondary-link-button" type="button" disabled={busy || !hasKey || !model.trim()}
              onClick={() => run('test')}>
              {action === 'test' ? <Loader2 className="spin" size={16} /> : <PlugZap size={16} />}
              测试连接
            </button>
            {config.apiKeySet ? (
              <button className="secondary-link-button" type="button" disabled={busy} onClick={() => run('clear')}>
                {action === 'clear' ? <Loader2 className="spin" size={16} /> : <Trash2 size={16} />}
                清除密钥
              </button>
            ) : null}
            <em className={config.enabled ? 'enabled' : ''}>
              {config.enabled ? '已向付费用户开放' : config.apiKeySet ? '仅管理员可用' : '待配置'}
            </em>
          </div>
        </form>
      ) : !error ? <p className="studio-agent-config-note">正在读取无审查模型配置...</p> : null}
      {error ? <div className="admin-billing-message error" role="alert"><AlertTriangle size={16} />{error}</div> : null}
      {message ? <div className="admin-billing-message success" role="status"><Check size={16} />{message}</div> : null}
    </section>
  );
}
