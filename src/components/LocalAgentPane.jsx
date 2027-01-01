import { memo, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle, ArrowUp, Brain, Check, ChevronLeft, ChevronRight, CircleDashed, CloudUpload, FileText, Globe, Images, ListChecks,
  Loader2, Paperclip, Pencil, Plus, RefreshCw, Search, ShieldQuestionMark, Square, SquareTerminal, Trash2, Unplug, Wrench, X,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { backendKey } from '../utils/desktopSession';
import { applySessionUpdate, browserKey, conversationRows, diffLines, folderName, saveBrowserKey, terminalCommand } from '../utils/localAgent';
import { ConnectGuide, CopyButton, Reconnect } from './LocalAgentConnection';
import LocalAgentImagePicker, { LibraryThumbnail } from './LocalAgentImagePicker';
import LocalAgentQuestion from './LocalAgentQuestion';
import { answerText, questionCopies, textQuestion } from '../utils/localAgentQuestions';
import useLocalAgentDelivery from '../hooks/useLocalAgentDelivery';
import { assetStem, isAssetDrag, readDraggedAsset } from '../utils/assetLibrary';
import { addLibraryImages, MAX_IMAGES, readImage, splitLibraryReferences } from '../utils/localAgentImages';
import { PromptFillContext } from '../utils/promptFill';
import { memoryEnabled, splitStudioMemory } from '../utils/localAgentMemory';
import LocalAgentResults from './LocalAgentResults';
import StudioAgentActionCard from './StudioAgentActionCard';
import {
  ClaudeBrandIcon, ComputerDeviceIcon, DeepSeekBrandIcon, GeminiBrandIcon, OpenAiBrandIcon,
  ModeAutoEditIcon, ModeFullAccessIcon, ModeManualIcon, ModePlanIcon, ModeReadOnlyIcon,
  ModelChipIcon, SiteAccessOffIcon, SiteAccessReadIcon, SiteAccessWriteIcon,
  ThoughtHighIcon, ThoughtLowIcon, ThoughtMediumIcon, ThoughtOffIcon, WorkspaceFolderIcon,
} from './LocalAgentIcons';
import { SingleDropdownControl } from './workspace/WorkspaceControls';

const TOOL_ICONS = { read: FileText, edit: Pencil, delete: Trash2, search: Search, execute: SquareTerminal, fetch: Globe };
const CONFIG_LABELS = { model: '模型', thought_level: '思考强度', mode: '权限模式' };
const CONFIG_ICONS = { mode: ModeManualIcon, model: ModelChipIcon, thought_level: ThoughtMediumIcon };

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

function formatTime(value) {
  const date = value ? new Date(value) : null;
  if (!date || Number.isNaN(date.getTime())) return '';
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
    : date.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' });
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

function EditSummary({ changes, cwd }) {
  const [expanded, setExpanded] = useState(false);
  const prefix = String(cwd).replaceAll('\\', '/').replace(/\/$/, '') + '/';
  return (
    <details className="agent-result-changes" onToggle={(event) => setExpanded(event.currentTarget.open)}>
      <summary>已编辑 {changes.length} 个文件</summary>
      {expanded && changes.map(({ path, diffs }) => {
        const label = path.replaceAll('\\', '/');
        return (
          <details key={path} className="local-agent-tool">
            <summary title={path}>{label.startsWith(prefix) ? label.slice(prefix.length) : label}</summary>
            {diffs.length ? diffs.map((diff, index) => <DiffView key={index} diff={diff} />)
              : <span className="local-agent-notice">Agent 只返回了文件名，请在本机查看改动。</span>}
          </details>
        );
      })}
    </details>
  );
}

function ToolItem({ item, active }) {
  const Icon = TOOL_ICONS[item.kind] || Wrench;
  const running = active && (item.status === 'pending' || item.status === 'in_progress');
  const label = (
    <>
      {running ? <Loader2 className="spin" size={12} /> : item.status === 'failed' ? <AlertTriangle size={12} /> : <Icon size={12} />}
      <span title={item.title}>{item.title}</span>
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

function ProcessDetails({ item, working }) {
  const [expanded, setExpanded] = useState(false);
  return (
    <details className="local-agent-process" onToggle={(event) => setExpanded(event.currentTarget.open)}>
      <summary>
        <ChevronRight size={14} aria-hidden="true" />
        {working && <Loader2 size={13} className="spin" aria-hidden="true" />}
        {working ? '正在处理' : '处理过程'}
        {item.tools > 0 && <span>· {item.tools} 次工具调用</span>}
        {item.failed > 0 && <span className="local-agent-failures"><AlertTriangle size={12} />{item.failed} 次失败</span>}
      </summary>
      {expanded && (
        <div className="local-agent-process-steps">
          {item.steps.map((step) => <ConversationItem key={step.id} item={step} active={item.active} />)}
        </div>
      )}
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

const ConversationItem = memo(function ConversationItem({ item, onAnswer, agentName, catalog, token, userId, read, fileLinks, active }) {
  switch (item.type) {
    case 'user': {
      const { text: raw, data } = splitStudioMemory(item.text);
      const { text, references } = splitLibraryReferences(raw);
      return (
        <div className="agent-message user">
          {references.length ? (
            <div className="local-agent-images">
              {references.map((reference, index) => (
                <span key={index} title={reference.name}>
                  <LibraryThumbnail asset={catalog.find((entry) => entry.id === reference.id)} token={token} userId={userId} name={reference.name} />
                  <small>{assetStem(reference.name)}</small>
                </span>
              ))}
            </div>
          ) : null}
          {text ? <p>{text}</p> : null}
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
        <LocalAgentResults item={item} read={read} supported={fileLinks} />
      </div>
    );
    case 'thought': return (
      <details className="agent-reasoning"><summary><Brain size={12} />思考过程</summary><p>{item.text}</p></details>
    );
    case 'tool': return <ToolItem item={item} active={active} />;
    case 'plan': return (
      <section className="local-agent-plan">
        <header>
          <ListChecks size={16} />执行计划
          <span>{item.entries.filter((entry) => entry.status === 'completed').length} / {item.entries.length}</span>
        </header>
        <ul aria-label="计划">
          {item.entries.map((entry, index) => (
            <li className={`is-${entry.status}`} key={index}>
              {entry.status === 'completed' ? <Check size={14} /> : active && entry.status === 'in_progress' ? <Loader2 className="spin" size={14} /> : <CircleDashed size={14} />}
              {entry.text}
            </li>
          ))}
        </ul>
      </section>
    );
    case 'permission': return <PermissionItem item={item} onAnswer={onAnswer} />;
    case 'question': {
      if (item.state === 'answered') return (
        <div className="agent-message user"><p>{answerText(item, item.answers) || '已确认'}</p></div>
      );
      return <p className="local-agent-notice">{item.state === 'declined' ? '已拒绝回答' : item.state === 'closed' ? '已结束提问' : '提问已取消'}</p>;
    }
    case 'error': return <div className="agent-error" role="alert"><AlertTriangle size={14} /><span>{item.text}</span></div>;
    default: return <p className="local-agent-notice">{item.text}</p>;
  }
});

// ---------------------------------------------------------------------------
// One conversation
// ---------------------------------------------------------------------------

function Conversation({ conversation, agentName, online, request, startSession, onReload, canFillPrompt, onFillPrompt,
  token, userId, workspace, role, library, hasGrant, onOpenRun, onOpenShot, onChange, draftOffer, onDraftTaken }) {
  const [input, setInput] = useState('');
  const [images, setImages] = useState([]);
  const [picking, setPicking] = useState(false);
  const [reading, setReading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState('');
  const [dismissed, setDismissed] = useState([]);
  const productionPrefix = `dreamina_production:${userId}:${conversation.bridgeId}:${conversation.agent}:`;
  const [production, setProduction] = useState(() => {
    if (!conversation.sessionId) return null;
    try {
      const actionId = localStorage.getItem(backendKey(productionPrefix + conversation.sessionId));
      if (actionId) return { actionId, kind: 'generation_plan', status: 'pending', updatedAt: 0, title: '导演托管' };
    } catch { /* Only keep this session's card. */ }
    return null;
  });
  const onProduction = useCallback((plan, targetId) => {
    setProduction(plan);
    try { localStorage.setItem(backendKey(productionPrefix + targetId), plan.actionId); } catch { /* The director history is still available. */ }
  }, [productionPrefix]);
  const { send, sending, canSteer, mustQueue, queue, remove, paused, sendFirst, stopDelivery } = useLocalAgentDelivery({
    conversation, online, request, startSession, token, userId, workspace, library, onFillPrompt, onProduction,
  });
  const listRef = useRef(null);
  const fileRef = useRef(null);
  const stickRef = useRef(true);
  const { agent, sessionId, items, running, config = [], commands = [], usage } = conversation;
  const model = config.find((option) => option.category === 'model');
  const accountModel = model?.options.find((entry) => entry.provider === 'deepseek-account' && /flash/i.test(entry.name));
  const usingApi = model?.options.some((entry) => entry.value === model.value && entry.provider === 'deepseek-official');
  const memoryKey = backendKey(`dreamina_memory:${userId}:${conversation.bridgeId}:${agent}:${conversation.cwd}`);
  const siteKey = memoryKey + ':site';
  const [siteMode, setSiteMode] = useState(() => {
    if (!conversation.siteTools) return 'off';
    try {
      const stored = localStorage.getItem(siteKey);
      if (['off', 'read', 'write', 'director'].includes(stored)) return stored;
    } catch { /* Per visit only. */ }
    const full = config.some((option) => option.category === 'mode' && /full[-_ ]?access|bypass|yolo/i.test(option.value));
    return full ? 'write' : memoryEnabled(memoryKey, conversation.cwd) ? 'read' : 'off';
  });
  const [siteFiles, setSiteFiles] = useState([]);
  const currentMode = running && conversation.siteAccess || siteMode;
  const resumeSite = running && conversation.runId && !hasGrant && ['read', 'write', 'director'].includes(conversation.siteAccess);
  const [remember, setRemember] = useState(() => memoryEnabled(memoryKey, conversation.cwd));
  const memoryHint = input.trim().startsWith('/') ? '斜杠命令不附带工作记忆'
    : remember ? '随消息附带预设、积分和创作参数' : '开启后随消息附带预设、积分和创作参数';
  const uploadHint = siteFiles.length ? siteFiles.map((file) => file.name).join('、') : '选择供网站工具上传的文件';
  const hasLibraryImages = images.some((image) => image.assetId);
  const [adopted, setAdopted] = useState(null);
  const { pending: incoming, clearPending } = library;
  if (incoming.length && incoming !== adopted) {
    const result = addLibraryImages(images, incoming, library.items);
    setImages(result.images);
    setError(result.error);
    setAdopted(incoming);
  }
  useEffect(() => {
    if (sessionId && incoming.length) clearPending(incoming);
  }, [sessionId, incoming, clearPending]);

  function attachAssets(assets) {
    const result = addLibraryImages(images, assets, library.items);
    setImages(result.images);
    setError(result.error);
  }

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
  const read = useCallback((itemId, file, signal, onProgress) => {
    if (!online) throw new Error('电脑离线，请重新连接后打开文件。');
    return request('file', { agent, sessionId, itemId, file }, { signal, onProgress });
  }, [agent, online, request, sessionId]);
  const promptFill = useMemo(() => ({ canFill: canFillPrompt, onFill: onFillPrompt }), [canFillPrompt, onFillPrompt]);

  useEffect(() => {
    const list = listRef.current;
    if (list && stickRef.current) list.scrollTop = list.scrollHeight;
  }, [items, running]);

  async function addImages(files) {
    if (reading || sending) return;
    const pictures = Array.from(files || []).filter(({ type }) => type.startsWith('image/'));
    const room = MAX_IMAGES - images.length;
    setError(pictures.length > room ? `每条消息最多添加 ${MAX_IMAGES} 张图片。` : '');
    if (!pictures.length || !room) return;
    setReading(true);
    try {
      const read = await Promise.all(pictures.slice(0, room).map(async (file) => ({ ...await readImage(file), file })));
      setImages((current) => [...current, ...read].slice(0, MAX_IMAGES));
    } catch {
      setError('无法读取这张图片，请换成 PNG 或 JPEG。');
    } finally {
      setReading(false);
    }
  }

  async function submit() {
    const text = input.trim();
    if ((!text && !images.length) || reading || sending || !online || conversation.stale) return;
    setError('');
    stickRef.current = true;
    try {
      await send({ text, images, siteMode: conversation.siteTools ? siteMode : 'off', files: siteFiles, remember });
      setInput((current) => (current.trim() === text ? '' : current));
      setImages((current) => current.filter((item) => !images.includes(item)));
      setSiteFiles([]);
    } catch (cause) {
      if (cause.name !== 'AbortError') setError(cause.message);
    }
  }

  async function replyToQuestion(item, action, answers, text) {
    if (item.state === 'pending') {
      await request('answer', { agent, sessionId, id: item.id, action, ...(action === 'accept' && { answers }) });
    } else if (action === 'accept') {
      await send({ text, images: [], siteMode: conversation.siteTools ? siteMode : 'off', files: [], remember });
    }
    setDismissed((current) => [...current, item.id]);
    stickRef.current = true;
  }

  const typedCommand = /^\/(\S*)$/.exec(input)?.[1];
  const suggestions = typedCommand === undefined ? []
    : commands.filter(({ name }) => name.toLowerCase().startsWith(typedCommand.toLowerCase())).slice(0, 6);
  const { questions, rows } = useMemo(() => {
    const questions = items.filter((item) => item.type === 'question' && ['pending', 'followup'].includes(item.state) && !dismissed.includes(item.id));
    const legacy = !conversation.forms && textQuestion(items);
    if (legacy && !dismissed.includes(legacy.id)) questions.push(legacy);
    return { questions, rows: conversationRows(items, running, questionCopies(items, questions)) };
  }, [items, running, conversation.forms, dismissed]);
  const question = questions.find((item) => item.state === 'pending' && !item.async) || questions[0];
  const waiting = running && !items.some(({ type, state }) => type === 'permission' && state === 'pending')
    && !(question?.state === 'pending' && !question.async);
  const workingRow = waiting && rows.at(-1)?.type === 'process' ? rows.at(-1) : null;
  const enqueue = Boolean(queue.length || mustQueue(input.trim()));
  const sendLabel = enqueue ? '加入待发送' : running ? '立即插话' : '发送';

  return (
    <>
      {sessionId && <div className="agent-message-list" ref={listRef} onScroll={({ currentTarget: list }) => {
        stickRef.current = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
      }}>
        {conversation.truncated ? <p className="local-agent-notice">较早的消息请在本机查看</p> : null}
        {!items.length ? (
          <div className="director-intro local-conversation-intro">
            <h2>{agentName}</h2>
            <p>工作文件夹 · {folderName(conversation.cwd)}</p>
          </div>
        ) : null}
        <PromptFillContext.Provider value={promptFill}>
          {rows.map((item) => {
            const key = `${item.type}:${item.id}`;
            if (item.type === 'process') return <ProcessDetails key={key} item={item} working={item === workingRow} />;
            if (item.type === 'changes') return <EditSummary key={key} changes={item.changes} cwd={conversation.cwd} />;
            return <ConversationItem key={key} agentName={agentName} item={item} onAnswer={answer}
              catalog={library.items} token={token} userId={userId} read={read} fileLinks={conversation.fileLinks} />;
          })}
        </PromptFillContext.Provider>
        {waiting && !workingRow ? <span className="agent-typing" role="status" aria-label={`${agentName} 正在处理`}><i /><i /><i /></span> : null}
      </div>}
      {production && <StudioAgentActionCard key={production.actionId} pinned initial={production} token={token}
        onCreditsChanged={onChange} onOpenRun={onOpenRun} onOpenShot={onOpenShot} canOpenShot={canFillPrompt} />}
      {question && <LocalAgentQuestion key={question.id} item={question} onReply={replyToQuestion} count={questions.length}
        disabled={sending || !online || Boolean(conversation.stale)}
        queued={question.state !== 'pending' && (mustQueue('') || Boolean(queue.length))} />}
      {queue.length > 0 && (
        <section className="local-agent-queue" aria-label="待发送消息">
          <header>待发送 · {queue.length}
            <small>{paused || '本轮完成后按顺序发送，请保留当前对话'}</small>
            {paused && !running && <button type="button" className="local-agent-link" disabled={sending || !online} onClick={sendFirst}>继续发送</button>}
          </header>
          {queue.map((draft, index) => (
            <div key={draft.id}>
              <span title={draft.text}>{draft.images.length ? `[${draft.images.length} 张图片] ` : ''}{draft.text}</span>
              <button type="button" className="local-agent-link" aria-label={`撤回第 ${index + 1} 条待发送消息`}
                disabled={sending && index === 0} onClick={() => remove(draft.id)}>撤回</button>
            </div>
          ))}
        </section>
      )}
      <form className={`agent-composer${dragging ? ' dragging' : ''}`} onSubmit={(event) => { event.preventDefault(); submit(); }}
        onDragOver={(event) => {
          if (!isAssetDrag(event.dataTransfer) && !event.dataTransfer?.types?.includes('Files')) return;
          event.preventDefault();
          event.dataTransfer.dropEffect = 'copy';
          setDragging(true);
        }}
        onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false); }}
        onDrop={(event) => {
          setDragging(false);
          if (!isAssetDrag(event.dataTransfer) && !event.dataTransfer?.files?.length) return;
          event.preventDefault();
          if (sending || reading) return;
          if (isAssetDrag(event.dataTransfer)) {
            const asset = readDraggedAsset(event.dataTransfer);
            if (asset) attachAssets([asset]);
          } else if (conversation.images) addImages(event.dataTransfer.files);
          else setError('当前 Agent 不支持本地图片，请从素材库选择参考图。');
        }}>
        {resumeSite && (
          <div className="local-agent-resume-site">
            <button type="button" className="local-agent-link" disabled={sending || !online}
              onClick={() => act('siteResume', { runId: conversation.runId },
                { mode: conversation.siteAccess, workspace, onFillPrompt })}>
              <RefreshCw size={13} />在此页恢复网站工具
            </button>
            <small>原网页将断开。{currentMode === 'write' ? '可修改数据、消耗积分，原页文件不会转移。' : '仅可查询。'}</small>
          </div>
        )}
        <div className="local-agent-reference-row" role="group" aria-label="网站权限与参考素材">
          {conversation.siteTools && (
            <div className="local-agent-picker is-site-mode">
              <SingleDropdownControl
                compact type="director" label="网站权限" icon={SiteAccessReadIcon}
                value={currentMode} disabled={sending || running}
                options={[
                  { value: 'off', label: '关闭', triggerLabel: '网站工具关闭', description: '不开放站内工具，工作记忆单独设置', icon: SiteAccessOffIcon },
                  { value: 'read', label: '仅读取', triggerLabel: '网站只读', description: '可查余额、预设、任务和素材。查询时请保持网页打开。', icon: SiteAccessReadIcon },
                  {
                    value: 'write', triggerLabel: '网站读写',
                    label: role === 'super_admin' ? '读写 · 超级管理员' : role === 'admin' ? '读写 · 管理员' : '读写',
                    description: '可提交创作、修改数据并消耗积分。操作时请保持网页打开。',
                    icon: SiteAccessWriteIcon,
                  },
                  {
                    value: 'director', triggerLabel: '全托管', label: '全托管 · 视频制作',
                    description: '参考图上传到本站，导演后台逐镜验收和联审。未设限时自动重拍不限次，成功后重拍也扣积分。',
                    icon: ModeAutoEditIcon,
                  },
                ]}
                onChange={(value) => {
                  setSiteMode(value);
                  setSiteFiles([]);
                  try { localStorage.setItem(siteKey, value); } catch { /* Per visit only. */ }
                }}
              />
            </div>
          )}
          <label className="local-agent-memory" title={memoryHint}>
            <input type="checkbox" aria-label="工作记忆" aria-description={memoryHint} checked={remember}
              disabled={sending} onChange={(event) => toggleMemory(event.target.checked)} />
            <span><span className="local-memory-prefix">工作</span>记忆</span>
          </label>
          <div className="local-agent-reference-actions">
            {conversation.siteTools && currentMode === 'write' && !running && (
              <>
                <label className="local-agent-files" title={uploadHint}>
                  <input aria-label="网站工具文件" title={uploadHint} type="file" multiple disabled={sending} onChange={(event) => {
                    setSiteFiles(Array.from(event.target.files || []));
                    event.target.value = '';
                  }} />
                  <CloudUpload size={15} />
                  {siteFiles.length ? <span>{siteFiles.length}<span className="local-upload-label"> 个文件</span></span>
                    : <span className="local-upload-label">站内上传</span>}
                </label>
                {siteFiles.length > 0 && (
                  <button type="button" className="local-upload-clear" aria-label="清空站内文件" title="清空站内文件" disabled={sending} onClick={() => setSiteFiles([])}>
                    <X size={14} />
                  </button>
                )}
              </>
            )}
            <button type="button" aria-label="从素材库选择图片" title="从素材库选择图片" aria-haspopup="dialog"
              disabled={sending || reading || images.length >= MAX_IMAGES} onClick={() => setPicking(true)}>
              <Images size={15} /><span className="local-library-label">素材库</span>
            </button>
          </div>
        </div>
        {!conversation.siteTools && <small className="local-agent-notice">更新本机桥接至 1.1 后可调用网站工具。</small>}
        {images.length ? (
          <div className="local-agent-images">
            {images.map((image) => (
              <span key={image.id} title={image.name}>
                {image.assetId
                  ? <LibraryThumbnail asset={library.items.find((asset) => asset.id === image.assetId)} token={token} userId={userId} name={image.name} />
                  : <img src={image.url} alt={image.name} />}
                <small>{assetStem(image.name)}</small>
                <button type="button" disabled={sending} aria-label={`移除 ${image.name}`} onClick={() => {
                  if (!sessionId && image.assetId) clearPending(incoming.filter(item => item.id === image.assetId));
                  setImages((current) => current.filter(({ id }) => id !== image.id));
                }}><X size={11} /></button>
              </span>
            ))}
          </div>
        ) : null}
        {currentMode === 'director' && !running && input.trim() && !input.trim().startsWith('/') && (
          <small className="local-agent-notice">参考图将上传至本站。后台验收，未设限时自动重拍不限次，另扣积分。</small>
        )}
        {hasLibraryImages && !conversation.images ? (
          <p className="local-agent-notice">当前 Agent 不支持识图，仅发送素材名称、分类和 ID。{!['write', 'director'].includes(siteMode) && '站内生成需开启读写权限。'}</p>
        ) : null}
        {error ? <p className="agent-attach-error" role="alert">{error}</p> : null}
        {usingApi && accountModel ? (
          <p className="local-agent-notice">当前通道需要 API Key。{' '}
            <button type="button" className="local-agent-link" disabled={running || !online}
              onClick={() => act('configure', { id: model.id, value: accountModel.value })}>切换至登录账号 · {accountModel.name}</button>
          </p>
        ) : null}
        {suggestions.length ? (
          <ul className="local-agent-commands" aria-label="可用命令">
            {suggestions.map(({ name, description }) => (
              <li key={name}><button type="button" onClick={() => setInput(`/${name} `)}><strong>/{name}</strong><small>{description}</small></button></li>
            ))}
          </ul>
        ) : null}
        <textarea rows={2} aria-label={`给 ${agentName} 发消息`} value={input}
          placeholder={!online ? '电脑离线，暂时不能发送' : !sessionId ? `给 ${agentName} 发消息，开始新对话` : running
            ? canSteer ? '输入补充说明，按 Enter 立即插话' : '输入补充说明，本轮完成后发送'
            : `给 ${agentName} 发消息，输入 / 查看命令`}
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
        <div className={`agent-composer-footer${running ? ' is-working' : ''}`}>
          {conversation.images ? (
            <>
              <input ref={fileRef} type="file" accept="image/*" multiple hidden onChange={(event) => { addImages(event.target.files); event.target.value = ''; }} />
              <button type="button" className="agent-attach-button" title="添加本地图片" aria-label="添加图片" disabled={sending || reading || images.length >= MAX_IMAGES}
                onClick={() => fileRef.current?.click()}><Paperclip size={15} /></button>
            </>
          ) : null}
          <div className="agent-composer-tools">
            {!sessionId && !input && !images.length && draftOffer.trim() && (
              <button type="button" className="local-agent-link" title="只填入未发送的文字，不包含附件或对话记录"
                onClick={(event) => {
                  setInput(draftOffer);
                  onDraftTaken();
                  event.currentTarget.form.querySelector('textarea').focus();
                }}>带入站内草稿</button>
            )}
            {config.filter(({ category }) => CONFIG_LABELS[category]).map((option) => (
              <SingleDropdownControl key={option.id} compact type="director" label={CONFIG_LABELS[option.category]}
                icon={option.category === 'model' ? (brandIconForToken(`${agent} ${agentName}`) || CONFIG_ICONS.model) : CONFIG_ICONS[option.category]}
                value={option.value} disabled={running || !online}
                options={option.options.map((entry) => ({
                  value: entry.value,
                  label: option.category === 'mode' && /full[-_ ]?access|bypass|yolo/i.test(entry.value)
                    ? '完全访问'
                    : (entry.provider === 'deepseek-account' ? '账号 · ' : entry.provider === 'deepseek-official' ? 'API · ' : '')
                      + entry.name.replace(/ \(recommended\)$/i, ''),
                  description: entry.description,
                  icon: localConfigOptionIcon(option.category, entry, `${agent} ${agentName}`, option.options),
                }))}
                onChange={(value) => { if (value !== option.value) act('configure', { id: option.id, value }); }} />
            ))}
          </div>
          {usage?.size ? <small className="local-agent-usage" title="上下文占用">{Math.round((usage.used / usage.size) * 100)}%</small> : null}
          {running && (
            <button className="agent-send stop" type="button" title="停止" aria-label="停止"
              onClick={() => { stopDelivery(); act('cancel'); }}><Square size={12} /></button>
          )}
          <button className="agent-send" type="submit" title={sendLabel} aria-label={sendLabel}
            disabled={(!input.trim() && !images.length) || reading || sending || !online || conversation.stale}>
            {sending || reading ? <Loader2 className="spin" size={16} /> : <ArrowUp size={16} />}
          </button>
        </div>
        {conversation.stale ? <button type="button" className="local-agent-link" onClick={onReload}>连接曾中断，点此同步最新内容</button> : null}
      </form>
      {picking && <LocalAgentImagePicker library={library} token={token} userId={userId} images={images} vision={conversation.images}
        onAdd={attachAssets} onClose={() => setPicking(false)} />}
    </>
  );
}

// ---------------------------------------------------------------------------
// The pane
// ---------------------------------------------------------------------------

export default function LocalAgentPane({ ref, active, token, userId, canFillPrompt, onFillPrompt, workspace, role, onChange, library,
  onOpenRun, onOpenShot, connection, computer, choice, setChoice, onBack, onRunning, draftOffer, onDraftTaken }) {
  const [connecting, setConnecting] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [listing, setListing] = useState(null);
  const [conversation, setConversation] = useState(null);
  const [draftSession, setDraftSession] = useState(null);
  const [loading, setLoading] = useState('');
  const [error, setError] = useState('');
  // Updates that arrive while a conversation is being opened, replayed on its snapshot.
  const openingRef = useRef(null);
  const conversationRef = useRef(null);
  const requestVersion = useRef(0);

  const onUpdate = useCallback((bridgeId, update) => {
    if (openingRef.current?.bridgeId === bridgeId) openingRef.current.updates.push(update);
    if (conversationRef.current?.bridgeId === bridgeId) setConversation((current) => applySessionUpdate(current, update));
  }, []);
  const { bridges, error: listError, refresh, call, disconnect, forgetAccess, grants } = connection;
  useEffect(() => { conversationRef.current = conversation; }, [conversation]);
  useEffect(() => { onRunning(Boolean(conversation?.running)); }, [conversation?.running, onRunning]);

  const { bridge, agent, device, authorised } = computer;
  const bridgeId = bridge?.id;
  const quickStart = bridge?.quickStart;
  const agentId = agent?.id;
  const preferred = device.folders?.[agentId];
  const folder = listing?.folders.includes(preferred) ? preferred : listing?.folders[0] || '';
  const request = useCallback((method, params, access) => call(bridgeId, method, params, access), [bridgeId, call]);

  function rememberDevice(changes) {
    setChoice((current) => ({
      bridgeId, devices: { ...current.devices, [bridgeId]: { ...current.devices[bridgeId], ...changes } },
    }));
  }

  const resetView = useCallback(() => {
    requestVersion.current += 1;
    openingRef.current = null;
    setLoading('');
    conversationRef.current = null;
    setConversation(null);
    setDraftSession(null);
    setConnecting(false);
    setListing(null);
    setError('');
  }, []);

  function choose(id) {
    if (bridgeId) forgetAccess(bridgeId);
    resetView();
    setChoice((current) => ({ ...current, bridgeId: id }));
  }

  const loadSessions = useCallback(async () => {
    const version = ++requestVersion.current;
    setLoading('sessions');
    setError('');
    try {
      const result = await call(bridgeId, 'sessions', { agent: agentId });
      if (version !== requestVersion.current) return;
      setListing(result);
      setChoice((current) => {
        const saved = current.devices[bridgeId];
        const folder = saved?.folders?.[agentId];
        return { bridgeId, devices: { ...current.devices, [bridgeId]: {
          ...saved, agent: agentId, name: result.agent?.name || agentId, quickStart,
          folders: { ...saved?.folders, [agentId]: result.folders.includes(folder) ? folder : result.folders[0] },
        } } };
      });
    } catch (requestError) {
      if (version === requestVersion.current) setError(requestError.message);
    } finally {
      if (version === requestVersion.current) setLoading('');
    }
  }, [agentId, bridgeId, quickStart, call, setChoice]);

  const show = useCallback(async (method, params) => {
    const version = ++requestVersion.current;
    setLoading(params.sessionId || method);
    setError('');
    openingRef.current = { bridgeId, updates: [] };
    try {
      const snapshot = await call(bridgeId, method, params);
      if (version !== requestVersion.current) return;
      if (!snapshot?.sessionId || snapshot.agent !== params.agent || (params.sessionId && snapshot.sessionId !== params.sessionId)) {
        throw new Error('本机会话与所选模型不匹配，请重新加载。');
      }
      const updates = openingRef.current?.updates || [];
      const opened = updates.reduce(applySessionUpdate, { ...snapshot, bridgeId });
      if (method === 'create') setDraftSession(opened.sessionId);
      conversationRef.current = opened;
      setConversation(opened);
      return opened;
    } catch (requestError) {
      if (version === requestVersion.current) setError(requestError.message);
    } finally {
      if (version === requestVersion.current) {
        setLoading('');
        openingRef.current = null;
      }
    }
  }, [bridgeId, call]);
  const startSession = useCallback(() => show('create', { agent: agentId, cwd: folder }), [agentId, folder, show]);

  const reopen = useCallback((reload = false) => {
    const current = conversationRef.current;
    if (current) show('open', { agent: current.agent, sessionId: current.sessionId, reload });
  }, [show]);
  const online = Boolean(bridge?.online);
  const usable = active && online && authorised && agentId && !agent.problem;
  const newChat = useCallback(() => {
    if (!usable || connecting) return;
    resetView();
    loadSessions();
  }, [usable, connecting, resetView, loadSessions]);
  useImperativeHandle(ref, () => ({ onUpdate, reopen, resetView, newChat }), [onUpdate, reopen, resetView, newChat]);
  useEffect(() => {
    if (online) return undefined;
    const timer = setTimeout(resetView, 0);
    return () => clearTimeout(timer);
  }, [online, resetView]);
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
    resetView();
    setChoice((current) => ({ ...current, bridgeId: connectedId }));
    refresh();
  }, [refresh, resetView, setChoice]);

  async function disconnectBridge() {
    setDisconnecting(true);
    setError('');
    try {
      await disconnect(bridgeId);
      resetView();
    } catch (cause) {
      setError(cause.message);
      refresh();
    } finally {
      setDisconnecting(false);
    }
  }

  async function removeBridge() {
    if (!window.confirm(`移除「${bridge.name}」将撤销配对，下次需要重新授权。本机对话仍保留。确定移除？`)) return;
    try {
      await apiRequest(`/local-agent/bridges/${encodeURIComponent(bridge.id)}`, { method: 'DELETE', authToken: token });
      saveBrowserKey(userId, bridge.id, '');
      forgetAccess(bridge.id);
      resetView();
      const devices = { ...choice.devices };
      delete devices[bridge.id];
      setChoice({ devices });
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
    if (!active) return null;
    const alternate = bridges.find(({ id }) => id !== bridgeId && browserKey(userId, id));
    return (
      <ConnectGuide token={token} userId={userId} reconnecting={Boolean(bridge) && !authorised && !connecting} onConnected={onConnected}
        onCancel={connecting ? () => setConnecting(false) : alternate ? () => choose(alternate.id) : onBack} />
    );
  }

  const agentName = agent?.name || 'agent';
  const problem = error || listError || agent?.problem;
  const terminal = conversation ? terminalCommand(conversation) : '';
  const disconnectButton = online && (
    <button type="button" className="local-agent-disconnect" disabled={disconnecting} onClick={disconnectBridge}
      title="停止这台电脑的桥接及其运行中的 Agent，保留配对、配置和对话">
      {disconnecting ? <Loader2 size={14} className="spin" /> : <Unplug size={14} />}断开
    </button>
  );
  const chatting = online && conversation?.bridgeId === bridgeId && conversation.agent === agentId;
  const ready = online && !agent?.problem && agentId && listing?.agent?.id === agentId;
  const editor = chatting ? conversation : ready ? {
    bridgeId, agent: agentId, sessionId: null, cwd: folder, seq: 0, items: [], running: false,
    images: Boolean(listing.agent.images), siteTools: !/^1\.0\./.test(bridge.version),
  } : null;
  // Keep the composer alive when the first message creates its session. A
  // deliberate history selection gets that conversation's own permissions.
  const editorKey = chatting && conversation.sessionId !== draftSession ? conversation.sessionId : 'new:' + folder;
  return (
    <>
      {chatting ? (
        <div className="local-agent-bar">
          <button type="button" className="agent-icon-button" title="全部对话" aria-label="全部对话" onClick={newChat}>
            <ChevronLeft size={16} />
          </button>
          <span className={`local-agent-dot ${online ? 'is-online' : ''}`} aria-hidden="true" />
          <span>
            <strong>{conversation.title || listing?.sessions?.find(item => item.sessionId === conversation.sessionId)?.title || '新对话'}</strong>
            <small title={conversation.cwd}>{agentName} · {folderName(conversation.cwd)}
              {conversation.items.some((item) => item.type === 'question' && item.state === 'pending')
                ? ' · 有待回答的问题' : conversation.running ? ' · 处理中' : ''}</small>
          </span>
          {terminal ? <CopyButton text={terminal} label="在终端继续" /> : null}
          <button type="button" className="agent-icon-button" title="同步本机最新内容" aria-label="同步本机最新内容"
            disabled={!online || conversation.running || Boolean(loading)} onClick={() => reopen(true)}>
            <RefreshCw className={loading ? 'spin' : ''} size={14} />
          </button>
          {disconnectButton}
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
                  description: up ? '在线 · 已连接本机桥接' : '已保存配对 · 等待重新连接',
                  icon: ComputerDeviceIcon,
                }))}
                disabled={disconnecting}
                onChange={(value) => choose(value)}
              />
            </div>
          ) : <span><strong>{bridge.name}</strong><small>{online ? '已连接' : '离线'}</small></span>}
          {disconnectButton}
          <button type="button" className="agent-icon-button" title="连接另一台电脑" aria-label="连接另一台电脑" disabled={disconnecting} onClick={() => setConnecting(true)}><Plus size={15} /></button>
          <button type="button" className="agent-icon-button" title="移除这台电脑并撤销配对" aria-label="移除这台电脑" disabled={disconnecting} onClick={removeBridge}><Trash2 size={14} /></button>
        </div>
      )}

      {chatting ? (problem && <p className="local-agent-problem" role="alert">{problem}</p>) : (
        <div className="local-agent-home">
          {!ready && library.pending.length > 0 && (
            <p className="local-agent-notice">已选 {library.pending.length} 张素材库图片，请打开或新建对话。{' '}
              <button type="button" className="local-agent-link" onClick={() => library.clearPending(library.pending)}>清空</button>
            </p>
          )}
          {!online ? (
            <Reconnect key={bridgeId} bridge={bridge} userId={userId} refresh={refresh} device={device}
              agentIcon={<AgentBrandIcon token={device.name} size={16} fallbackTerminal />} onPair={() => setConnecting(true)} />
          ) : (
            <>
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
                      onChange={(value) => rememberDevice({ folders: { ...device.folders, [agentId]: value } })}
                    />
                  </div>
                  <button type="button" className="local-agent-primary" disabled={Boolean(loading)} onClick={startSession}>
                    {loading === 'create' ? <Loader2 className="spin" size={14} /> : <Plus size={14} />}新对话
                  </button>
                </div>
              ) : null}
              {/^1\.[0123]\./.test(bridge.version) ? (
                <p className="local-agent-notice">当前桥接 {bridge.version}。等本轮完成后断开，更新至 1.4 可预览和下载本机文件、回答问题及即时插话。</p>
              ) : quickStart === false ? (
                <p className="local-agent-notice">断开后可设置快捷启动，保留配对。</p>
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
              ) : <p className="local-agent-empty">直接发送消息，开始第一段对话。</p>}
            </>
          ) : null}
        </div>
      )}
      {editor && (
        <Conversation key={`${bridgeId}:${agentId}:${editorKey}`} conversation={editor} agentName={agentName}
          draftOffer={draftOffer} onDraftTaken={onDraftTaken}
          online={!disconnecting && (chatting || !loading)} startSession={startSession}
          hasGrant={grants.some((grant) => grant.bridgeId === bridgeId && grant.agent === agentId && grant.sessionId === editor.sessionId)}
          token={token} userId={userId} role={role} workspace={workspace} library={library}
          onOpenRun={onOpenRun} onOpenShot={onOpenShot} onChange={onChange}
          request={request} onReload={() => reopen()} canFillPrompt={canFillPrompt} onFillPrompt={onFillPrompt} />
      )}
    </>
  );
}
