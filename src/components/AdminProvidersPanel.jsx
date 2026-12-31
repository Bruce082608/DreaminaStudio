import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, Check, Cpu, Loader2, PlugZap, RefreshCw, Save, Trash2, Zap } from 'lucide-react';
import { apiRequest } from '../utils/api';
import { formatDate } from '../utils/formatters';
import { modelMenuLabel, zexiModels, zexiStatusLabels } from '../config/creation';
import '../styles/admin-billing.css';
import '../styles/admin-studio-agent.css';

const KEY_SOURCE_LABELS = {
  admin: '后台配置',
  environment: '服务器环境变量',
  none: '未配置',
};

const JOB_STATUS_LABELS = {
  claimed: '已领取',
  running: '生成中',
};

const ZEXI_PATH = '/admin/providers/zexi';

function ZexiSettings({ authToken }) {
  const [status, setStatus] = useState(null);
  const [selected, setSelected] = useState('');
  const [key, setKey] = useState('');
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const groups = Array.isArray(status?.groups) ? status.groups : [];
  const lane = groups.find(({ group }) => group === selected) || groups[0];

  useEffect(() => {
    let cancelled = false;
    apiRequest(ZEXI_PATH, { authToken, cache: 'no-store' })
      .then((result) => { if (!cancelled) setStatus(result); })
      .catch((err) => { if (!cancelled) setError(err.message); });
    return () => { cancelled = true; };
  }, [authToken]);

  async function run(action) {
    if (busy) return;
    setBusy(action);
    setMessage('');
    setError('');
    try {
      if (action === 'refresh') {
        setStatus(await apiRequest(ZEXI_PATH, { authToken, cache: 'no-store' }));
      } else if (action === 'check') {
        const result = await apiRequest(`${ZEXI_PATH}/check`, {
          authToken, method: 'POST', body: JSON.stringify({ group: lane.group }),
        });
        setStatus({ ...status, groups: status.groups.map((item) => item.group === lane.group
          ? { ...item, ...(result.allowedModels ? { allowedModels: result.allowedModels, schemaModels: result.schemaModels, pausedUntil: 0, lastError: '' } : {}) } : item) });
        if (!result.ok) throw new Error(result.message || '权限查询失败');
        setMessage(result.message || '已更新模型权限');
      } else {
        const clear = action === 'clear';
        const payload = clear ? { clearApiKey: true } : { apiKey: key.trim() };
        setStatus(await apiRequest(ZEXI_PATH, {
          authToken, method: 'PUT', body: JSON.stringify({ group: lane.group, ...payload }),
        }));
        setKey('');
        setMessage(clear ? '已清除该组后台密钥' : '已保存该组密钥，可查询模型权限');
      }
    } catch (err) {
      setError(action === 'save' ? '保存失败，请核对密钥并重试' : err.message);
    } finally {
      setBusy('');
    }
  }

  return (
    <>
      <div className="admin-billing-subhead">
        <div><span>泽西视频 API{status?.maxConcurrency != null ? ` · 并发 ${status.maxConcurrency} 路` : ''}</span><strong>分组密钥与模型权限</strong></div>
        <button type="button" className="secondary-link-button" disabled={Boolean(busy)} onClick={() => run('refresh')}>
          <RefreshCw size={16} className={busy === 'refresh' ? 'spin' : ''} />刷新泽西状态
        </button>
      </div>
      {error && <div className="admin-billing-message error" role="alert"><AlertTriangle size={16} />{error}</div>}
      {message && <div className="admin-billing-message success" role="status"><Check size={16} />{message}</div>}
      {status && !lane && <p className="studio-agent-config-note">未读取到泽西分组，请刷新状态。</p>}
      {lane && <form onSubmit={(event) => { event.preventDefault(); if (key.trim()) run('save'); }}>
        <label>
          <span>泽西密钥分组</span>
          <select value={lane.group} disabled={Boolean(busy)} onChange={(event) => {
            setSelected(event.target.value);
            setKey('');
            setMessage('');
            setError('');
          }}>
            {status.groups.map((item) => <option key={item.group} value={item.group}>{item.label} · {item.configured ? '已配置' : '未配置'}</option>)}
          </select>
        </label>
        <label>
          <span>泽西 API Key · {KEY_SOURCE_LABELS[lane.source] || '未配置'}</span>
          <input type="password" autoComplete="new-password" spellCheck="false" disabled={Boolean(busy)} maxLength="1024"
            value={key} onChange={(event) => setKey(event.target.value)} placeholder={lane.configured ? '已配置，输入新密钥可替换' : '输入本组密钥'} />
        </label>
        {lane.pausedUntil > 0 && <p className="studio-agent-config-note">暂停至 {formatDate(lane.pausedUntil)}</p>}
        {lane.lastError && <p className="studio-agent-config-note">最近错误：{lane.lastError}</p>}
        <div className="admin-notification-actions">
          <button className="primary-button" type="submit" disabled={Boolean(busy) || !key.trim()}><Save size={16} />保存密钥</button>
          <button className="secondary-link-button" type="button" disabled={Boolean(busy || key.trim()) || !lane.configured} onClick={() => run('check')}>
            {busy === 'check' ? <Loader2 className="spin" size={16} /> : <PlugZap size={16} />}查询模型权限
          </button>
          {lane.source === 'admin' && <button className="secondary-link-button" type="button" disabled={Boolean(busy)} onClick={() => run('clear')}>
            <Trash2 size={16} />清除密钥
          </button>}
        </div>
        <p className="studio-agent-config-note">只读查询已保存密钥的权限，不创建任务。请在「积分与充值 → 模型定价」手动上架模型。</p>
        {lane.models.map((model) => (
          <p className="studio-agent-config-note" key={model}>
            <strong>{modelMenuLabel('text2video', model)}</strong> · {zexiStatusLabels[zexiModels[model]?.status] || '官网状态未知'} · {lane.allowedModels == null
              ? (zexiModels[model]?.status === 'unavailable' ? '未核对，默认禁用' : '权限未查询')
              : !lane.allowedModels.includes(model) ? '未授权'
              : lane.schemaModels?.includes(model) ? '已授权 · 有参数定义' : '已授权 · 参数待验证'}
          </p>
        ))}
      </form>}
    </>
  );
}

export default function AdminProvidersPanel({ auth }) {
  const [status, setStatus] = useState(null);
  const [keys, setKeys] = useState({ minimax: '', ark: '' });
  const [action, setAction] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    const loaded = await apiRequest('/admin/providers/status', { authToken: auth?.token, cache: 'no-store' });
    setStatus(loaded);
    return loaded;
  }, [auth?.token]);

  useEffect(() => {
    let cancelled = false;
    const load = () => refresh().catch((requestError) => {
      if (!cancelled) setError(requestError.message);
    });
    load();
    const timer = setInterval(load, 15000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [refresh]);

  async function run(name, task, successMessage) {
    setAction(name);
    setMessage('');
    setError('');
    try {
      const result = await task();
      if (successMessage) setMessage(typeof successMessage === 'function' ? successMessage(result) : successMessage);
      await refresh();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setAction('');
    }
  }

  function saveKey(provider, { clear = false } = {}) {
    const field = provider === 'minimax' ? 'minimaxApiKey' : 'arkApiKey';
    const label = provider === 'minimax' ? 'MiniMax' : '方舟';
    return run(`${provider}-${clear ? 'clear' : 'save'}`, async () => {
      await apiRequest(`/admin/${provider}/config`, {
        method: 'PUT',
        authToken: auth?.token,
        body: JSON.stringify({ [field]: clear ? null : (keys[provider] || '').trim() || null, clearApiKey: clear }),
      });
      setKeys((current) => ({ ...current, [provider]: '' }));
    }, clear ? `已清除后台保存的${label} API Key` : `${label} API Key 已保存，通道暂停状态已解除`);
  }

  function testKey(provider) {
    return run(`${provider}-test`, async () => {
      const result = await apiRequest(`/admin/${provider}/config/test`, { method: 'POST', authToken: auth?.token });
      if (!result.ok) throw new Error(result.message);
      return result;
    }, (result) => result.message);
  }

  function renderKeyCard(provider, lane, title, placeholder) {
    const paused = Boolean(lane?.paused);
    return (
      <form
        key={provider}
        onSubmit={(event) => {
          event.preventDefault();
          saveKey(provider);
        }}
      >
        <p className="studio-agent-config-note">
          <strong>{title}</strong>：{!lane.configured ? '未配置 API Key' : paused ? `已暂停至 ${formatDate(Number(lane.pausedUntil || 0))}` : '可用'}
          {' · '}密钥来源：{KEY_SOURCE_LABELS[lane.apiKeySource] || '未配置'}
          {lane.apiKeyHint ? `（末四位 ${lane.apiKeyHint}）` : ''}
          {' · '}并发 {lane.maxConcurrency} 路 · {lane.baseUrl}
        </p>
        {!lane.publicBaseUrl ? (
          <p className="studio-agent-config-note">未配置 DREAMINA_PUBLIC_BASE_URL：带参考视频/音频的任务会失败。</p>
        ) : null}
        {lane.lastError ? (
          <p className="studio-agent-config-note">最近错误：{lane.lastError}{lane.lastErrorAt ? `（${formatDate(lane.lastErrorAt)}）` : ''}</p>
        ) : null}
        <label>
          <span>{title} API Key</span>
          <input
            type="password"
            value={keys[provider] || ''}
            onChange={(event) => setKeys((current) => ({ ...current, [provider]: event.target.value }))}
            placeholder={lane.configured ? '已配置，留空保持不变' : placeholder}
            maxLength="1024"
            autoComplete="new-password"
            spellCheck="false"
          />
        </label>
        <div className="admin-notification-actions">
          <button className="primary-button" disabled={busy || !(keys[provider] || '').trim()} type="submit">
            {action === `${provider}-save` ? <Loader2 className="spin" size={16} /> : <Save size={16} />}
            保存密钥
          </button>
          <button className="secondary-link-button" disabled={busy || !lane.configured} onClick={() => testKey(provider)} type="button">
            {action === `${provider}-test` ? <Loader2 className="spin" size={16} /> : <PlugZap size={16} />}
            测试连接
          </button>
          {lane.apiKeySource === 'admin' ? (
            <button className="secondary-link-button" disabled={busy} onClick={() => saveKey(provider, { clear: true })} type="button">
              {action === `${provider}-clear` ? <Loader2 className="spin" size={16} /> : <Trash2 size={16} />}
              清除密钥
            </button>
          ) : null}
        </div>
      </form>
    );
  }

  const comfy = status?.comfyui;
  const busy = Boolean(action);

  return (
    <section className="admin-notification-config studio-agent-config">
      <div className="admin-billing-subhead">
        <div>
          <span>按条计价通道</span>
          <strong>MiniMax · 火山方舟 · 泽西 · 本地 ComfyUI</strong>
        </div>
        <Zap size={18} />
      </div>

      {error ? <div className="admin-billing-message error" role="alert"><AlertTriangle size={16} />{error}</div> : null}
      {message ? <div className="admin-billing-message success" role="status"><Check size={16} />{message}</div> : null}

      {status ? (
        <>
          {renderKeyCard('minimax', status.minimax, 'MiniMax', '在 MiniMax 开放平台「账户管理 > 接口密钥」创建')}
          {renderKeyCard('ark', status.ark, '火山方舟', '在方舟控制台「API Key 管理」创建')}

          <div className="admin-billing-subhead">
            <div>
              <span>本机 Worker</span>
              <strong>Wan2.2 · 本地（仅管理员）</strong>
            </div>
            <Cpu size={18} />
          </div>
          <p className="studio-agent-config-note">
            {!comfy.configured
              ? '未配置 DREAMINA_COMFY_WORKER_TOKEN，本地通道不可用。'
              : comfy.online
                ? `在线 · ${comfy.workerId || 'worker'}${comfy.comfy?.device ? ` · ${comfy.comfy.device}` : ''}${Number.isFinite(comfy.comfy?.vramFreeMb) ? ` · 剩余显存 ${comfy.comfy.vramFreeMb} MB` : ''}`
                : comfy.lastSeenAt
                  ? `离线（最近心跳 ${formatDate(comfy.lastSeenAt)}${comfy.accepting ? '' : '，Worker 已暂停接单'}）`
                  : '离线：请在本机启动 tools/comfy_worker/run_comfy_worker.ps1'}
          </p>
          <p className="studio-agent-config-note">
            排队 {comfy.queued} 个
            {comfy.running?.length
              ? ` · ${comfy.running.map((job) => `${JOB_STATUS_LABELS[job.status] || job.status} ${job.progress}%`).join('、')}`
              : ' · 当前空闲'}
          </p>
          <div className="admin-notification-actions">
            <button className="secondary-link-button" disabled={busy} onClick={() => run('refresh', refresh)} type="button">
              {action === 'refresh' ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}
              刷新状态
            </button>
          </div>
        </>
      ) : !error ? <p className="admin-pricing-loading">正在读取通道状态...</p> : null}
      <ZexiSettings authToken={auth?.token} />
    </section>
  );
}
