import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle, ArrowUp, Brain, Check, ChevronLeft, CircleDashed, Coins, Copy, FileText, Globe, KeyRound, Laptop, ListChecks,
  Loader2, Paperclip, Pencil, Plus, RefreshCw, Search, ShieldQuestionMark, Square, SquareTerminal, Trash2, Wrench, X,
} from 'lucide-react';
import { API_BASE_URL, apiRequest } from '../utils/api';
import { desktopGetServerConfig, isRealDesktopHost } from '../utils/desktopBridge';
import { backendKey } from '../utils/desktopSession';
import {
  applySessionUpdate, browserKey, connectCommand, createBrowserKey, detectPlatform, diffLines, folderName, saveBrowserKey,
  START_COMMAND, terminalCommand,
} from '../utils/localAgent';
import { PromptFillContext } from '../utils/promptFill';
import { memoryEnabled, splitStudioMemory, withStudioMemory } from '../utils/localAgentMemory';
import useLocalAgent from '../hooks/useLocalAgent';
import AgentMarkdown from './AgentMarkdown';
import {
  ClaudeBrandIcon, ComputerDeviceIcon, DeepSeekBrandIcon, GeminiBrandIcon, OpenAiBrandIcon,
  ModeAutoEditIcon, ModeFullAccessIcon, ModeManualIcon, ModePlanIcon, ModeReadOnlyIcon,
  ModelChipIcon, SiteAccessOffIcon, SiteAccessReadIcon, SiteAccessWriteIcon,
  ThoughtHighIcon, ThoughtLowIcon, ThoughtMediumIcon, ThoughtOffIcon, WorkspaceFolderIcon,
} from './LocalAgentIcons';
import { SingleDropdownControl } from './workspace/WorkspaceControls';
import '../styles/local-agent.css';

const PAIRING_POLL_MS = 1500;
const MAX_IMAGES = 4;
const MAX_IMAGE_SIDE = 1568;
const CHOICE_STORAGE_KEY = 'dreamina_local_agent_choice';
const TOOL_ICONS = { read: FileText, edit: Pencil, delete: Trash2, search: Search, execute: SquareTerminal, fetch: Globe };
const CONFIG_LABELS = { model: '模型', thought_level: '思考强度', mode: '权限模式' };
const CONFIG_ICONS = { mode: ModeManualIcon, model: ModelChipIcon, thought_level: ThoughtMediumIcon };
const PLATFORMS = [{ id: 'windows', label: 'Windows' }, { id: 'unix', label: 'macOS / Linux' }];

function AgentBrandIcon({ token = '', size = 16, fallbackTerminal = false }) {
  const lower = String(token).toLowerCase();
  if (/claude|sonnet|opus|haiku|anthropic/.test(lower)) return <ClaudeBrandIcon size={size} />;
  if (/deepseek|\bdsh\b/.test(lower)) return <DeepSeekBrandIcon size={size} />;
  if (/gpt|codex|openai|\bo[134](?:-|\b)/.test(lower)) return <OpenAiBrandIcon size={size} />;
  if (/gemini/.test(lower)) return <GeminiBrandIcon size={size} />;
  return fallbackTerminal ? <SquareTerminal size={size} /> : null;
}

function brandIconForToken(token = '') {
  const lower = String(token).toLowerCase();
  if (/claude|sonnet|opus|haiku|anthropic/.test(lower)) return ClaudeBrandIcon;
  if (/deepseek|\bdsh\b/.test(lower)) return DeepSeekBrandIcon;
  if (/gpt|codex|openai|\bo[134](?:-|\b)/.test(lower)) return OpenAiBrandIcon;
  if (/gemini/.test(lower)) return GeminiBrandIcon;
  return null;
}

function localConfigOptionIcon(category, option = {}, agentHint = '', allOptions = []) {
  const token = `${option.value || ''} ${option.name || ''}`.toLowerCase();
  if (category === 'mode') {
    if (/full[-_ ]?access|bypass|yolo|danger|dont[-_ ]?ask/.test(token)) return ModeFullAccessIcon;
    if (/plan|architect/.test(token)) return ModePlanIcon;
    if (/accept[-_ ]?edit|auto[-_ ]?edit|workspace[-_ ]?write/.test(token)) return ModeAutoEditIcon;
    if (/read[-_ ]?only|readonly|inspect/.test(token)) return ModeReadOnlyIcon;
    return ModeManualIcon;
  }
  if (category === 'model') {
    return brandIconForToken(token) || brandIconForToken(agentHint) || ModelChipIcon;
  }
  if (category === 'thought_level') {
    const val = String(option.value || '').trim().toLowerCase();
    if (/^(off|none|disabled)$/.test(val) || /关闭/.test(token)) return ThoughtOffIcon;
    if (/minimal|low|fast|快速/.test(token)) return ThoughtLowIcon;
    if (/\b(max|xhigh)\b|deep|extended|深度|深入/.test(token)) return ThoughtHighIcon;
    if (/\bhigh\b/.test(token)) {
      const hasHigher = allOptions.some((entry) => /\b(max|xhigh)\b|deep|extended/i.test(`${entry.value || ''} ${entry.name || ''}`));
      return hasHigher ? ThoughtMediumIcon : ThoughtHighIcon;
    }
    return ThoughtMediumIcon;
  }
  return ModelChipIcon;
}

function readChoice() {
  try {
    return JSON.parse(window.localStorage.getItem(backendKey(CHOICE_STORAGE_KEY))) || {};
  } catch {
    return {};
  }
}

function writeChoice(choice) {
  try {
    window.localStorage.setItem(backendKey(CHOICE_STORAGE_KEY), JSON.stringify(choice));
  } catch {
    // Only a convenience; the pane works without storage.
  }
}

function formatTime(value) {
  const date = value ? new Date(value) : null;
  if (!date || Number.isNaN(date.getTime())) return '';
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
    : date.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' });
}

/** Large photos are scaled down before they are sent to the agent. */
async function readImage(file) {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, MAX_IMAGE_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  const context = canvas.getContext('2d');
  context.fillStyle = '#ffffff';
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const url = canvas.toDataURL('image/jpeg', 0.88);
  return { id: crypto.randomUUID(), name: file.name, url, mimeType: 'image/jpeg', data: url.slice(url.indexOf(',') + 1) };
}

function CopyButton({ text, label = '复制' }) {
  const [feedback, setFeedback] = useState(null);
  const copied = feedback?.value === text && feedback.ok;
  useEffect(() => {
    if (!feedback) return undefined;
    const timer = setTimeout(() => setFeedback(null), feedback.ok ? 1500 : 15000);
    return () => clearTimeout(timer);
  }, [feedback]);
  return (
    <>
    <button type="button" className="local-agent-copy" onClick={async () => {
      try {
        await navigator.clipboard.writeText(text);
        setFeedback({ value: text, ok: true });
      } catch {
        setFeedback({ value: text, ok: false });
      }
    }}>
      {copied ? <Check size={13} /> : <Copy size={13} />}{copied ? '已复制' : label}
    </button>
    {feedback?.value === text && !feedback.ok ? (
      <input className="local-agent-copy-fallback" aria-label="复制失败，请手动复制命令" value={text}
        readOnly autoFocus onFocus={event => event.target.select()} />
    ) : null}
    </>
  );
}

// ---------------------------------------------------------------------------
// Connecting a computer
// ---------------------------------------------------------------------------

function ConnectGuide({ token, userId, reconnecting, onConnected, onCancel }) {
  const [full, setFull] = useState(false);
  const [platform, setPlatform] = useState(detectPlatform);
  const [offer, setOffer] = useState(null);
  const [seconds, setSeconds] = useState(0);
  const [expired, setExpired] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function requestCode() {
    setBusy(true);
    setError('');
    setExpired(false);
    try {
      // The Windows / Mac app serves this page from a local proxy; the bridge needs the real site.
      const server = isRealDesktopHost() ? await desktopGetServerConfig() : null;
      const siteUrl = server?.serverUrl?.replace(/\/+$/, '') || window.location.origin;
      const apiUrl = server ? `${siteUrl}${server.apiPrefix ?? '/api'}` : new URL(API_BASE_URL, window.location.origin).href;
      const pairing = await apiRequest('/local-agent/pairings', { method: 'POST', authToken: token,
        requestPolicy: { requestLabel: '获取连接命令', timeoutMs: 12000 } });
      const lifetime = Number(pairing.expiresIn) || 600;
      setSeconds(lifetime);
      setOffer({ ...pairing, expiresAt: Date.now() + lifetime * 1000, key: createBrowserKey(), siteUrl, apiUrl });
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (!offer) return undefined;
    let timer = null;
    const controller = new AbortController();
    const tick = () => {
      const remaining = Math.max(0, Math.ceil((offer.expiresAt - Date.now()) / 1000));
      setSeconds(remaining);
      if (!remaining) {
        setOffer(null);
        setExpired(true);
        setError('');
      }
    };
    const clock = setInterval(tick, 1000);
    document.addEventListener('visibilitychange', tick);
    async function check() {
      try {
        const { status, bridgeId } = await apiRequest(`/local-agent/pairings/${encodeURIComponent(offer.id)}`, {
          authToken: token, signal: controller.signal, requestPolicy: { timeoutMs: 8000 },
        });
        if (controller.signal.aborted) return;
        setError('');
        if (status === 'paired') {
          saveBrowserKey(userId, bridgeId, offer.key);
          onConnected(bridgeId);
          return;
        }
        if (status === 'expired') {
          setOffer(null);
          setExpired(true);
          return;
        }
      } catch {
        if (controller.signal.aborted) return;
        setError('暂时无法检查连接状态，正在重试。');
      }
      timer = setTimeout(check, PAIRING_POLL_MS);
    }
    timer = setTimeout(check, PAIRING_POLL_MS);
    return () => {
      controller.abort();
      clearTimeout(timer);
      clearInterval(clock);
      document.removeEventListener('visibilitychange', tick);
    };
  }, [offer, onConnected, token, userId]);

  const command = offer ? connectCommand({ platform, ...offer }) + (full ? ' --default-full-access' : '') : '';
  return (
    <div className="local-agent-guide">
      {onCancel ? <button type="button" className="local-agent-back" onClick={onCancel}><ChevronLeft size={14} />返回</button> : null}
      <div className={offer ? 'local-connect-intro' : 'local-connect-intro is-start'}>
        <h2>{reconnecting ? '授权这个浏览器' : '连接本机 Agent'}</h2>
        <p>{reconnecting
          ? '这台电脑已连接过。在那台电脑上运行下方命令，即可授权当前浏览器。'
          : '用电脑上已登录的 Claude Code、Codex 或 dsh，在网页和终端之间继续同一段对话。'}</p>
      </div>
      {!offer ? (
        <>
          {expired ? <p className="local-agent-hint">上一个连接码已过期。</p> : null}
          <button type="button" className="local-agent-primary" disabled={busy} onClick={requestCode}>
            {busy ? <Loader2 className="spin" size={14} /> : <Laptop size={14} />}获取连接命令
          </button>
        </>
      ) : (
        <>
          <div className="local-agent-tabs" role="group" aria-label="电脑系统">
            {PLATFORMS.map(({ id, label }) => (
              <button key={id} type="button" aria-pressed={platform === id} onClick={() => setPlatform(id)}>{label}</button>
            ))}
          </div>
          <label className="local-agent-memory">
            <input type="checkbox" checked={full} onChange={(e) => setFull(e.target.checked)} />
            记住完全访问（可读写本机文件、联网和执行命令）
          </label>
          <div className="local-agent-command">
            <code>{command}</code>
            <CopyButton text={command} label="复制命令" />
          </div>
          <p>{platform === 'windows' ? '粘贴到 PowerShell' : '粘贴到终端'}运行，并保持窗口打开。需要 Node.js 22 或更新版本。</p>
          <p className="local-agent-waiting"><Loader2 className="spin" size={13} />等待电脑连接，命令有效期还剩
            <time>{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}</time>
          </p>
        </>
      )}
      {error ? <p className="local-agent-problem" role="alert">{error}</p> : null}
      <ul className="local-agent-notes">
        <li><KeyRound size={15} />连接命令含有授权密钥，请勿分享。</li>
        <li><ShieldQuestionMark size={15} />启用完全访问后，Agent 可以直接操作电脑，无需逐次确认。</li>
        <li><Coins size={15} />聊天使用本机账号，调用站内付费功能会消耗积分。</li>
      </ul>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Conversation items
// ---------------------------------------------------------------------------

function DiffView({ diff }) {
  return (
    <figure className="local-agent-diff">
      <figcaption title={diff.path}>{folderName(diff.path)}</figcaption>
      <pre>{diffLines(diff).map(({ type, text }, index) => (
        <span className={`is-${type}`} key={index}>{type === 'added' ? '+ ' : type === 'removed' ? '- ' : '  '}{text}{'\n'}</span>
      ))}</pre>
    </figure>
  );
}

function ToolItem({ item }) {
  const Icon = TOOL_ICONS[item.kind] || Wrench;
  const running = item.status === 'pending' || item.status === 'in_progress';
  const label = (
    <>
      {running ? <Loader2 className="spin" size={12} /> : item.status === 'failed' ? <AlertTriangle size={12} /> : <Icon size={12} />}
      <span>{item.title}</span>
    </>
  );
  const command = item.command && item.command !== item.title ? item.command : '';
  if (!item.text && !item.diffs?.length && !command) {
    return <div className={`local-agent-tool ${item.status === 'failed' ? 'is-failed' : ''}`}><div className="local-agent-tool-label">{label}</div></div>;
  }
  return (
    <details className={`local-agent-tool ${item.status === 'failed' ? 'is-failed' : ''}`}>
      <summary className="local-agent-tool-label">{label}</summary>
      {command ? <pre>{command}</pre> : null}
      {item.diffs?.map((diff, index) => <DiffView diff={diff} key={index} />)}
      {item.text ? <pre>{item.text}</pre> : null}
    </details>
  );
}

function PermissionItem({ item, onAnswer }) {
  const [sending, setSending] = useState('');
  if (item.state !== 'pending') {
    return <p className="local-agent-notice">{item.state === 'cancelled' ? '已取消确认' : `已选择：${item.answer}`}</p>;
  }
  return (
    <section className="local-agent-permission" aria-label="需要你确认">
      <strong><ShieldQuestionMark size={15} />需要你确认</strong>
      <p>{item.title}</p>
      {item.command && item.command !== item.title ? <pre>{item.command}</pre> : null}
      <div>
        {item.options.map((option) => (
          <button key={option.id} type="button" className={option.kind === 'allow_once' ? 'is-allow' : ''} disabled={Boolean(sending)}
            onClick={async () => {
              setSending(option.id);
              if (!await onAnswer(item.id, option.id)) setSending('');
            }}>
            {sending === option.id ? <Loader2 className="spin" size={12} /> : null}{option.name}
          </button>
        ))}
      </div>
    </section>
  );
}

function memoryValue(value) {
  if (value == null) return '未读取';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (Array.isArray(value)) return value.map(memoryValue).join(' · ') || '暂无';
  if (typeof value !== 'object') return String(value);
  return Object.entries(value).filter(([, field]) => field != null && field !== '')
    .map(([name, field]) => {
      if (name === '时长秒') return `${field} 秒`;
      if (name === '时间戳秒') return new Date(field * 1000).toLocaleString('zh-CN');
      return `${name} ${memoryValue(field)}`;
    }).join(' · ') || '未指定';
}

const ConversationItem = memo(function ConversationItem({ item, onAnswer, agentName }) {
  switch (item.type) {
    case 'user': {
      const { text, data } = splitStudioMemory(item.text);
      return (
        <div className="agent-message user">
          <p>{text}</p>
          {data ? (
            <details className="local-agent-snapshot">
              <summary>工作记忆 · {data.积分余额 == null ? '余额未知' : `${data.积分余额} 积分`}{!data.导演预设 ? ' · 预设未读取' : ''}</summary>
              <dl>{Object.entries(data).map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{label === '读取时间' ? new Date(value).toLocaleString('zh-CN') : memoryValue(value)}</dd>
                </div>
              ))}</dl>
            </details>
          ) : null}
        </div>
      );
    }
    case 'assistant': return (
      <div className="agent-message assistant">
        <div className="agent-author"><AgentBrandIcon token={agentName} size={16} fallbackTerminal />{agentName}</div>
        <AgentMarkdown text={item.text} />
      </div>
    );
    case 'thought': return (
      <details className="agent-reasoning"><summary><Brain size={12} />思考过程</summary><p>{item.text}</p></details>
    );
    case 'tool': return <ToolItem item={item} />;
    case 'plan': return (
      <section className="local-agent-plan">
        <header>
          <ListChecks size={16} />执行计划
          <span>{item.entries.filter((entry) => entry.status === 'completed').length} / {item.entries.length}</span>
        </header>
        <ul aria-label="计划">
          {item.entries.map((entry, index) => (
            <li className={`is-${entry.status}`} key={index}>
              {entry.status === 'completed' ? <Check size={14} /> : entry.status === 'in_progress' ? <Loader2 className="spin" size={14} /> : <CircleDashed size={14} />}
              {entry.text}
            </li>
          ))}
        </ul>
      </section>
    );
    case 'permission': return <PermissionItem item={item} onAnswer={onAnswer} />;
    case 'error': return <div className="agent-error" role="alert"><AlertTriangle size={14} /><span>{item.text}</span></div>;
    default: return <p className="local-agent-notice">{item.text}</p>;
  }
});

// ---------------------------------------------------------------------------
// One conversation
// ---------------------------------------------------------------------------

function Conversation({ conversation, agentName, online, request, onReload, canFillPrompt, onFillPrompt, token, userId, workspace, role }) {
  const [input, setInput] = useState('');
  const [images, setImages] = useState([]);
  const [error, setError] = useState('');
  const [sending, setSending] = useState(false);
  const listRef = useRef(null);
  const fileRef = useRef(null);
  const stickRef = useRef(true);
  const { agent, sessionId, items, running, config = [], commands = [], usage } = conversation;
  const memoryKey = backendKey(`dreamina_memory:${userId}:${conversation.bridgeId}:${agent}:${conversation.cwd}`);
  const siteKey = memoryKey + ':site';
  const [siteMode, setSiteMode] = useState(() => {
    if (!conversation.siteTools) return 'off';
    try {
      const stored = localStorage.getItem(siteKey);
      if (['off', 'read', 'write'].includes(stored)) return stored;
    } catch { /* Per visit only. */ }
    const full = config.some((option) => option.category === 'mode' && /full[-_ ]?access|bypass|yolo/i.test(option.value));
    return full ? 'write' : memoryEnabled(memoryKey, conversation.cwd) ? 'read' : 'off';
  });
  const [siteFiles, setSiteFiles] = useState([]);
  const [remember, setRemember] = useState(() => memoryEnabled(memoryKey, conversation.cwd));
  const pending = useRef(null);
  useEffect(() => () => pending.current?.abort(), [token]);

  function toggleMemory(enabled) {
    setRemember(enabled);
    try { localStorage.setItem(memoryKey, enabled ? '1' : '0'); } catch { /* Per visit only. */ }
  }

  const act = useCallback(async (method, params = {}, access) => {
    setError('');
    try {
      await request(method, { agent, sessionId, ...params }, access);
      return true;
    } catch (requestError) {
      setError(requestError.message);
      return false;
    }
  }, [agent, request, sessionId]);
  const answer = useCallback((id, optionId) => act('permission', { id, optionId }), [act]);
  const promptFill = useMemo(() => ({ canFill: canFillPrompt, onFill: onFillPrompt }), [canFillPrompt, onFillPrompt]);

  useEffect(() => {
    const list = listRef.current;
    if (list && stickRef.current) list.scrollTop = list.scrollHeight;
  }, [items, running]);

  async function addImages(files) {
    const pictures = Array.from(files || []).filter(({ type }) => type.startsWith('image/')).slice(0, MAX_IMAGES - images.length);
    if (!pictures.length) return;
    try {
      const read = await Promise.all(pictures.map(readImage));
      setImages((current) => [...current, ...read].slice(0, MAX_IMAGES));
    } catch {
      setError('无法读取这张图片，请换成 PNG 或 JPEG。');
    }
  }

  async function submit() {
    const text = input.trim();
    if ((!text && !images.length) || running || pending.current || !online) return;
    const controller = new AbortController();
    pending.current = controller;
    setSending(true);
    setError('');
    stickRef.current = true;
    try {
      const message = remember ? await withStudioMemory(text, token, workspace, controller.signal, siteMode) : text;
      if (controller.signal.aborted) return;
      const access = text.startsWith('/') ? null : { mode: siteMode, files: siteFiles, workspace, onFillPrompt };
      const sent = await act('prompt', { text: message, images: images.map(({ data, mimeType }) => ({ data, mimeType })) }, access);
      if (sent) {
        setInput((current) => (current.trim() === text ? '' : current));
        setImages((current) => current.filter((item) => !images.includes(item)));
        setSiteFiles([]);
      }
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause.message);
    } finally {
      pending.current = null;
      setSending(false);
    }
  }

  const typedCommand = /^\/(\S*)$/.exec(input)?.[1];
  const suggestions = typedCommand === undefined ? []
    : commands.filter(({ name }) => name.toLowerCase().startsWith(typedCommand.toLowerCase())).slice(0, 6);
  const waiting = running && !items.some(({ type, state }) => type === 'permission' && state === 'pending');

  return (
    <>
      <div className="agent-message-list" ref={listRef} onScroll={({ currentTarget: list }) => {
        stickRef.current = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
      }}>
        {conversation.truncated ? <p className="local-agent-notice">较早的消息请在本机查看</p> : null}
        {!items.length ? (
          <div className="director-intro local-conversation-intro">
            <h2>和 {agentName} 开始对话</h2>
            <p>工作文件夹 · {folderName(conversation.cwd)}</p>
          </div>
        ) : null}
        <PromptFillContext.Provider value={promptFill}>
          {items.map((item) => <ConversationItem agentName={agentName} item={item} key={item.id} onAnswer={answer} />)}
        </PromptFillContext.Provider>
        {waiting ? <span className="agent-typing" role="status" aria-label={`${agentName} 正在处理`}><i /><i /><i /></span> : null}
      </div>
      <form className="agent-composer" onSubmit={(event) => { event.preventDefault(); submit(); }}
        onDragOver={(event) => { if (conversation.images && event.dataTransfer?.types?.includes('Files')) event.preventDefault(); }}
        onDrop={(event) => {
          if (!conversation.images || !event.dataTransfer?.files?.length) return;
          event.preventDefault();
          addImages(event.dataTransfer.files);
        }}>
        {conversation.siteTools ? (
          <div className="local-agent-site">
            <div className="local-agent-site-row">
              <span className="local-agent-site-label">网站权限</span>
              <div className="local-agent-picker is-site-mode">
                <SingleDropdownControl
                  compact
                  type="director"
                  label="网站权限"
                  icon={SiteAccessReadIcon}
                  value={siteMode}
                  disabled={sending || running}
                  options={[
                    { value: 'off', label: '关闭', description: '不向本机 Agent 开放站内工具', icon: SiteAccessOffIcon },
                    { value: 'read', label: '仅读取', description: '可查询余额、预设、任务与素材', icon: SiteAccessReadIcon },
                    {
                      value: 'write',
                      label: role === 'super_admin' ? '读写 · 超级管理员' : role === 'admin' ? '读写 · 管理员' : '读写',
                      description: '可提交创作、修改数据并消耗积分',
                      icon: SiteAccessWriteIcon,
                    },
                  ]}
                  onChange={(value) => {
                    setSiteMode(value);
                    setSiteFiles([]);
                    try { localStorage.setItem(siteKey, value); } catch { /* Per visit only. */ }
                  }}
                />
              </div>
              {siteMode === 'write' ? (
                <label className={`local-agent-files${siteFiles.length ? ' has-files' : ''}`}>
                  <input aria-label="网站工具文件" type="file" multiple disabled={sending || running} onChange={(event) => {
                    setSiteFiles(Array.from(event.target.files || []));
                    event.target.value = '';
                  }} />
                  <Paperclip size={13} /><span>{siteFiles.length ? `已选 ${siteFiles.length} 份文件` : '添加站内上传文件'}</span>
                </label>
              ) : null}
              {siteFiles.length ? (
                <button type="button" className="local-agent-site-clear" disabled={sending} onClick={() => setSiteFiles([])}>清空</button>
              ) : null}
            </div>
            {siteMode === 'write' ? (
              <small className="local-agent-site-hint">可直接修改站内数据、消耗积分。操作期间请保持网页打开。</small>
            ) : null}
          </div>
        ) : <small className="local-agent-notice">更新本机桥接至 1.1 后可调用网站工具。</small>}
        <label className="local-agent-memory">
          <input type="checkbox" checked={remember} disabled={sending} onChange={(event) => toggleMemory(event.target.checked)} />
          工作记忆
          <span>{remember ? (input.trim().startsWith('/') ? '斜杠命令不附带记忆' : '随消息发送预设、积分、用量和创作参数') : '不附带新的网站数据'}</span>
        </label>
        {images.length ? (
          <div className="local-agent-images">
            {images.map((image) => (
              <span key={image.id}>
                <img src={image.url} alt={image.name} />
                <button type="button" aria-label={`移除 ${image.name}`} onClick={() => setImages((current) => current.filter(({ id }) => id !== image.id))}><X size={11} /></button>
              </span>
            ))}
          </div>
        ) : null}
        {error ? <p className="agent-attach-error" role="alert">{error}</p> : null}
        {suggestions.length ? (
          <ul className="local-agent-commands" aria-label="可用命令">
            {suggestions.map(({ name, description }) => (
              <li key={name}><button type="button" onClick={() => setInput(`/${name} `)}><strong>/{name}</strong><small>{description}</small></button></li>
            ))}
          </ul>
        ) : null}
        <textarea rows={3} aria-label={`给 ${agentName} 发消息`} value={input}
          placeholder={online ? `给 ${agentName} 发消息，输入 / 查看命令` : '电脑离线，暂时不能发送'}
          onChange={(event) => setInput(event.target.value)}
          onPaste={(event) => {
            if (!conversation.images || !event.clipboardData?.files?.length) return;
            event.preventDefault();
            addImages(event.clipboardData.files);
          }}
          onKeyDown={(event) => {
            // isComposing: Enter confirms an IME candidate (Chinese input) and must not send.
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              submit();
            }
          }} />
        <div className="agent-composer-footer">
          {conversation.images ? (
            <>
              <input ref={fileRef} type="file" accept="image/*" multiple hidden onChange={(event) => { addImages(event.target.files); event.target.value = ''; }} />
              <button type="button" className="agent-attach-button" title="添加图片" aria-label="添加图片" disabled={images.length >= MAX_IMAGES}
                onClick={() => fileRef.current?.click()}><Paperclip size={15} /></button>
            </>
          ) : null}
          <div className="agent-composer-tools">
            {config.filter(({ category }) => CONFIG_LABELS[category]).map((option) => (
              <SingleDropdownControl key={option.id} compact type="director" label={CONFIG_LABELS[option.category]}
                icon={option.category === 'model' ? (brandIconForToken(`${agent} ${agentName}`) || CONFIG_ICONS.model) : CONFIG_ICONS[option.category]}
                value={option.value} disabled={running || !online}
                options={option.options.map((entry) => ({
                  value: entry.value,
                  label: option.category === 'mode' && /full[-_ ]?access|bypass|yolo/i.test(entry.value)
                    ? '完全访问'
                    : entry.name.replace(/ \(recommended\)$/i, ''),
                  description: entry.description,
                  icon: localConfigOptionIcon(option.category, entry, `${agent} ${agentName}`, option.options),
                }))}
                onChange={(value) => { if (value !== option.value) act('configure', { id: option.id, value }); }} />
            ))}
          </div>
          {usage?.size ? <small className="local-agent-usage" title="上下文占用">{Math.round((usage.used / usage.size) * 100)}%</small> : null}
          {running ? (
            <button className="agent-send stop" type="button" title="停止" aria-label="停止" onClick={() => act('cancel')}><Square size={12} /></button>
          ) : (
            <button className="agent-send" type="submit" title="发送" aria-label="发送" disabled={(!input.trim() && !images.length) || sending || !online}>
              {sending ? <Loader2 className="spin" size={16} /> : <ArrowUp size={16} />}
            </button>
          )}
        </div>
        {conversation.stale ? <button type="button" className="local-agent-link" onClick={onReload}>连接曾中断，点此同步最新内容</button> : null}
      </form>
    </>
  );
}

// ---------------------------------------------------------------------------
// The pane
// ---------------------------------------------------------------------------

export default function LocalAgentPane({ active, token, userId, canFillPrompt, onFillPrompt, workspace, role, onChange }) {
  const [choice, setChoice] = useState(readChoice);
  const [connecting, setConnecting] = useState(false);
  const [listing, setListing] = useState(null);
  const [folder, setFolder] = useState('');
  const [conversation, setConversation] = useState(null);
  const [loading, setLoading] = useState('');
  const [error, setError] = useState('');
  // Updates that arrive while a conversation is being opened, replayed on its snapshot.
  const openingRef = useRef(null);
  const conversationRef = useRef(null);
  const requestVersion = useRef(0);

  const onUpdate = useCallback((bridgeId, update) => {
    if (openingRef.current) openingRef.current.push(update);
    if (conversationRef.current?.bridgeId === bridgeId) setConversation((current) => applySessionUpdate(current, update));
  }, []);
  const reopenRef = useRef(() => {});
  const { bridges, error: listError, refresh, call } = useLocalAgent({
    active: active || Boolean(conversation?.running), token, userId, role, onChange, onUpdate, onReconnect: useCallback(() => reopenRef.current(), []),
  });
  useEffect(() => { conversationRef.current = conversation; }, [conversation]);

  const bridge = bridges?.find(({ id }) => id === choice.bridgeId) || bridges?.find(({ online }) => online) || bridges?.[0];
  const agents = bridge?.agents || [];
  const agent = agents.find(({ id }) => id === choice.agent) || agents.find(({ problem }) => !problem) || agents[0];
  const authorised = Boolean(bridge && browserKey(userId, bridge.id));
  const bridgeId = bridge?.id;
  const agentId = agent?.id;
  const request = useCallback((method, params, access) => call(bridgeId, method, params, access), [bridgeId, call]);

  function choose(changes) {
    requestVersion.current += 1;
    openingRef.current = null;
    setLoading('');
    const next = { bridgeId, agent: agentId, ...changes };
    setChoice(next);
    writeChoice(next);
    setConversation(null);
    setListing(null);
    setError('');
  }

  const loadSessions = useCallback(async () => {
    const version = ++requestVersion.current;
    setLoading('sessions');
    setError('');
    try {
      const result = await call(bridgeId, 'sessions', { agent: agentId });
      if (version !== requestVersion.current) return;
      setListing(result);
      setFolder((current) => (result.folders.includes(current) ? current : result.folders[0] || ''));
    } catch (requestError) {
      if (version === requestVersion.current) setError(requestError.message);
    } finally {
      if (version === requestVersion.current) setLoading('');
    }
  }, [agentId, bridgeId, call]);

  const show = useCallback(async (method, params) => {
    const version = ++requestVersion.current;
    setLoading(params.sessionId || method);
    setError('');
    openingRef.current = [];
    try {
      const snapshot = await call(bridgeId, method, params);
      if (version !== requestVersion.current) return;
      const updates = openingRef.current || [];
      setConversation(updates.reduce(applySessionUpdate, { ...snapshot, bridgeId }));
    } catch (requestError) {
      if (version === requestVersion.current) setError(requestError.message);
    } finally {
      if (version === requestVersion.current) {
        setLoading('');
        openingRef.current = null;
      }
    }
  }, [bridgeId, call]);

  const reopen = useCallback((reload = false) => {
    const current = conversationRef.current;
    if (current) show('open', { agent: current.agent, sessionId: current.sessionId, reload });
  }, [show]);
  useEffect(() => { reopenRef.current = () => reopen(); }, [reopen]);

  const online = Boolean(bridge?.online);
  const usable = active && online && authorised && agentId && !agent.problem;
  useEffect(() => {
    if (!usable || connecting || conversationRef.current) return undefined;
    const timer = setTimeout(loadSessions, 0);
    return () => clearTimeout(timer);
  }, [connecting, loadSessions, usable]);
  // A missed update leaves a gap: fetch the whole conversation again.
  const stale = Boolean(conversation?.stale);
  useEffect(() => {
    if (!stale || !online) return undefined;
    const timer = setTimeout(() => reopen(), 0);
    return () => clearTimeout(timer);
  }, [online, reopen, stale]);

  const onConnected = useCallback((connectedId) => {
    setConnecting(false);
    setListing(null);
    setChoice((current) => {
      const next = { ...current, bridgeId: connectedId };
      writeChoice(next);
      return next;
    });
    refresh();
  }, [refresh]);

  async function removeBridge() {
    if (!window.confirm(`移除「${bridge.name}」？那台电脑上的桥接会停止，本机的对话不受影响。`)) return;
    try {
      await apiRequest(`/local-agent/bridges/${encodeURIComponent(bridge.id)}`, { method: 'DELETE', authToken: token });
      saveBrowserKey(userId, bridge.id, '');
      choose({ bridgeId: null, agent: null });
      refresh();
    } catch (requestError) {
      setError(requestError.message);
    }
  }

  if (bridges === null) return <p className="agent-history-state"><Loader2 className="spin" size={14} /> 正在读取连接…</p>;
  if (!bridge && listError && !connecting) {
    return <div className="local-agent-guide">
      <p className="local-agent-problem" role="alert">{listError}</p>
      <button type="button" className="local-agent-primary" onClick={() => refresh()}>重新读取连接</button>
    </div>;
  }
  if (connecting || !bridge || !authorised) {
    return (
      <ConnectGuide token={token} userId={userId} reconnecting={Boolean(bridge) && !authorised && !connecting} onConnected={onConnected}
        onCancel={connecting ? () => setConnecting(false) : undefined} />
    );
  }

  const agentName = agent?.name || 'agent';
  const problem = error || listError || agent?.problem;
  const terminal = conversation ? terminalCommand(conversation) : '';
  return (
    <>
      {conversation ? (
        <div className="local-agent-bar">
          <button type="button" className="agent-icon-button" title="全部对话" aria-label="全部对话" onClick={() => { setConversation(null); loadSessions(); }}>
            <ChevronLeft size={16} />
          </button>
          <span className={`local-agent-dot ${online ? 'is-online' : ''}`} aria-hidden="true" />
          <span>
            <strong>{conversation.title || listing?.sessions?.find(item => item.sessionId === conversation.sessionId)?.title || '新对话'}</strong>
            <small title={conversation.cwd}>{agentName} · {folderName(conversation.cwd)}{!online ? ' · 离线' : conversation.running ? ' · 处理中' : ''}</small>
          </span>
          {terminal ? <CopyButton text={terminal} label="在终端继续" /> : null}
          <button type="button" className="agent-icon-button" title="同步本机最新内容" aria-label="同步本机最新内容"
            disabled={!online || conversation.running || Boolean(loading)} onClick={() => reopen(true)}>
            <RefreshCw className={loading ? 'spin' : ''} size={14} />
          </button>
        </div>
      ) : (
        <div className="local-agent-bar">
          <span className={`local-agent-dot ${online ? 'is-online' : ''}`} aria-hidden="true" />
          {bridges.length > 1 ? (
            <div className="local-agent-picker is-bar-picker">
              <SingleDropdownControl
                compact
                type="director"
                label="电脑"
                icon={ComputerDeviceIcon}
                value={bridge.id}
                options={bridges.map(({ id, name, online: up }) => ({
                  value: id,
                  label: `${name}${up ? '' : '（离线）'}`,
                  description: up ? '在线 · 已连接本机桥接' : '离线 · 需在本机终端重启桥接',
                  icon: ComputerDeviceIcon,
                }))}
                onChange={(value) => choose({ bridgeId: value, agent: null })}
              />
            </div>
          ) : <span><strong>{bridge.name}</strong><small>{online ? '已连接' : '离线'}</small></span>}
          <button type="button" className="agent-icon-button" title="连接另一台电脑" aria-label="连接另一台电脑" onClick={() => setConnecting(true)}><Plus size={15} /></button>
          <button type="button" className="agent-icon-button" title="移除这台电脑" aria-label="移除这台电脑" onClick={removeBridge}><Trash2 size={14} /></button>
        </div>
      )}

      {conversation ? (
        <>
          {problem ? <p className="local-agent-problem" role="alert">{problem}</p> : null}
          <Conversation key={`${conversation.bridgeId}:${conversation.agent}:${conversation.sessionId}`} conversation={conversation} agentName={agentName} online={online && conversation.bridgeId === bridgeId}
            token={token} userId={userId} role={role} workspace={workspace}
            request={request} onReload={() => reopen()} canFillPrompt={canFillPrompt} onFillPrompt={onFillPrompt} />
        </>
      ) : (
        <div className="local-agent-home">
          {!online ? (
            <div className="local-agent-offline">
              <p>电脑离线。在那台电脑的终端里重新启动桥接：</p>
              <div className="local-agent-command"><code>{START_COMMAND}</code><CopyButton text={START_COMMAND} label="复制命令" /></div>
            </div>
          ) : (
            <>
              <div className="local-agent-tabs" role="group" aria-label="选择 agent">
                {agents.map(({ id, name }) => (
                  <button key={id} type="button" aria-pressed={id === agentId} onClick={() => choose({ agent: id })}>
                    <AgentBrandIcon token={`${id} ${name}`} size={14} />{name}
                  </button>
                ))}
              </div>
              {listing ? (
                <div className="local-agent-new">
                  <div className="local-agent-picker is-folder-picker">
                    <SingleDropdownControl
                      compact
                      type="director"
                      label="工作文件夹"
                      icon={WorkspaceFolderIcon}
                      value={folder}
                      options={listing.folders.map((entryPath) => ({
                        value: entryPath,
                        label: folderName(entryPath) || entryPath,
                        description: entryPath,
                        icon: WorkspaceFolderIcon,
                      }))}
                      onChange={(value) => setFolder(value)}
                    />
                  </div>
                  <button type="button" className="local-agent-primary" disabled={Boolean(loading)} onClick={() => show('create', { agent: agentId, cwd: folder })}>
                    {loading === 'create' ? <Loader2 className="spin" size={14} /> : <Plus size={14} />}新对话
                  </button>
                </div>
              ) : null}
            </>
          )}
          {problem ? (
            <p className="local-agent-problem" role="alert">{problem}
              {online && !agent?.problem ? <button type="button" className="local-agent-link" onClick={loadSessions}>重试</button> : null}
            </p>
          ) : null}
          {loading === 'sessions' && !listing ? <p className="agent-history-state"><Loader2 className="spin" size={14} /> 正在启动 {agentName}…</p> : null}
          {online && listing ? (
            <>
              <h3><ListChecks size={13} />本机的对话</h3>
              {listing.sessions.length ? (
                <ul className="agent-history-list">
                  {listing.sessions.map((session) => (
                    <li key={session.sessionId}>
                      <button type="button" className="agent-history-item" disabled={Boolean(loading)}
                        onClick={() => show('open', { agent: agentId, sessionId: session.sessionId })}>
                        <strong>{session.title}</strong>
                        <small title={session.cwd}>
                          {loading === session.sessionId ? '正在打开…' : [folderName(session.cwd), formatTime(session.updatedAt)].filter(Boolean).join(' · ')}
                        </small>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : <p className="local-agent-empty">还没有对话，从上面新建一个。</p>}
            </>
          ) : null}
        </div>
      )}
    </>
  );
}
