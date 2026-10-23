import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useChat } from '@ai-sdk/react';
import { DefaultChatTransport } from 'ai';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  AlertTriangle,
  ArrowUp,
  Bot,
  Check,
  ChevronLeft,
  Clapperboard,
  Copy,
  History,
  ImageIcon,
  Loader2,
  MessageSquarePlus,
  PanelRightClose,
  Square,
  Trash2,
  WandSparkles,
} from 'lucide-react';
import { API_BASE_URL, apiRequest } from '../utils/api';
import '../styles/studio-agent.css';

const MAX_MESSAGE_CHARS = 4000;
const CONVERSATION_STORAGE_KEY = 'dreamina_studio_agent_conversation';

const TOOL_LABELS = {
  get_studio_options: '查询任务类型与定价',
  get_my_balance: '查询积分余额',
  estimate_cost: '估算积分',
  list_my_references: '读取参考素材',
  list_my_runs: '读取历史任务',
  get_run_status: '查询任务进度',
};

const RUN_STATUS_LABELS = {
  queued: '排队中',
  generating: '生成中',
  reconciling: '同步结果中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

const SUGGESTIONS = [
  '帮我构思一个 10 秒的咖啡产品广告',
  '我还有多少积分？够生成几条视频？',
  '文生视频、图生视频和全能参考有什么区别？',
  '我最近的生成任务进度怎么样？',
];

function readStored(key) {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStored(key, value) {
  try {
    if (value == null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    // Storage can be unavailable (private mode); the sidebar still works without it.
  }
}

function newConversationId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `conv-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function describeError(error) {
  if (!error) return '';
  const raw = error.responseBody || error.message || '';
  try {
    const parsed = JSON.parse(raw);
    if (typeof parsed?.detail === 'string') return parsed.detail;
  } catch {
    // Not JSON: fall through to the plain message.
  }
  if (/failed to fetch|networkerror/i.test(raw)) return '网络连接失败，请检查网络后重试';
  return raw || 'AI 导演暂时不可用，请稍后再试';
}

function formatConversationTime(seconds) {
  if (!seconds) return '';
  const date = new Date(seconds * 1000);
  const sameDay = date.toDateString() === new Date().toDateString();
  return sameDay
    ? date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
    : date.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' });
}

function textOf(node) {
  if (node == null || typeof node === 'boolean') return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(textOf).join('');
  return textOf(node.props?.children);
}

function toolNameOf(part) {
  if (part.type === 'dynamic-tool') return part.toolName;
  if (part.type.startsWith('tool-')) return part.type.slice(5);
  return null;
}

// Passed through context so the markdown components below keep a stable identity;
// rebuilding them on every workspace render would remount each prompt block.
const PromptFillContext = createContext({ canFill: false, onFill: () => false });

function PromptBlock({ children }) {
  const { canFill, onFill } = useContext(PromptFillContext);
  const text = textOf(children).replace(/\n$/, '');
  const [copied, setCopied] = useState(false);
  const [filled, setFilled] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }

  function fill() {
    if (onFill(text)) {
      setFilled(true);
      setTimeout(() => setFilled(false), 1500);
    }
  }

  return (
    <div className="agent-prompt-block">
      <pre>{children}</pre>
      <div className="agent-prompt-actions">
        <button type="button" onClick={copy}>
          {copied ? <Check size={13} /> : <Copy size={13} />}
          {copied ? '已复制' : '复制'}
        </button>
        <button
          type="button"
          className="primary"
          disabled={!canFill}
          aria-label={filled ? '已填入' : '填入创作台'}
          title={canFill ? '把这段提示词填入左侧创作台' : '当前任务生成中，暂时不能修改提示词'}
          onClick={fill}
        >
          {filled ? <Check size={13} /> : <WandSparkles size={13} />}
          {filled ? '已填入' : '填入创作台'}
        </button>
      </div>
    </div>
  );
}

const MARKDOWN_COMPONENTS = {
  pre: ({ children }) => <PromptBlock>{children}</PromptBlock>,
  a: ({ children, href }) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>,
};
const REMARK_PLUGINS = [remarkGfm];
const DISALLOWED_ELEMENTS = ['img'];

function AssistantMarkdown({ text }) {
  return (
    <div className="agent-markdown">
      <ReactMarkdown
        remarkPlugins={REMARK_PLUGINS}
        components={MARKDOWN_COMPONENTS}
        disallowedElements={DISALLOWED_ELEMENTS}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}

function RunCards({ runs, onOpenRun }) {
  if (!runs?.length) return null;
  return (
    <div className="agent-run-cards">
      {runs.slice(0, 5).map((run) => {
        const details = [
          run.taskLabel,
          RUN_STATUS_LABELS[run.status] || run.status,
          run.status === 'generating' && typeof run.progress === 'number' ? `${run.progress}%` : '',
        ].filter(Boolean).join(' · ');
        return (
          <button className="agent-run-card" key={run.id} type="button" onClick={() => onOpenRun(run.id)}>
            {run.mediaType === 'image' ? <ImageIcon size={14} /> : <Clapperboard size={14} />}
            <span>
              <strong>{run.idea || '未命名任务'}</strong>
              <small>{details}</small>
            </span>
            <em>打开</em>
          </button>
        );
      })}
    </div>
  );
}

function ToolStep({ part, onOpenRun }) {
  const name = toolNameOf(part);
  const label = TOOL_LABELS[name] || '调用工具';
  const output = part.state === 'output-available' ? part.output : null;
  const failed = part.state === 'output-error' || Boolean(output?.error);
  const running = part.state === 'input-streaming' || part.state === 'input-available';

  let runs = null;
  if (output && !output.error) {
    if (name === 'list_my_runs') runs = output.runs;
    if (name === 'get_run_status') runs = [output];
  }

  return (
    <div className={`agent-tool-step ${failed ? 'failed' : ''}`}>
      <span className="agent-tool-label">
        {running ? <Loader2 className="spin" size={12} /> : null}
        {!running && !failed ? <Check size={12} /> : null}
        {failed ? <AlertTriangle size={12} /> : null}
        {label}
        {failed ? <small>{output?.error || part.errorText || '未完成'}</small> : null}
      </span>
      {runs ? <RunCards runs={runs} onOpenRun={onOpenRun} /> : null}
    </div>
  );
}

function MessageItem({ message, onOpenRun }) {
  if (message.role === 'user') {
    const text = message.parts.filter((part) => part.type === 'text').map((part) => part.text).join('\n');
    return <div className="agent-message user"><p>{text}</p></div>;
  }
  if (message.role !== 'assistant') return null;

  return (
    <div className="agent-message assistant">
      {message.parts.map((part, index) => {
        const key = `${message.id}-${index}`;
        if (part.type === 'text') {
          return part.text ? <AssistantMarkdown key={key} text={part.text} /> : null;
        }
        if (toolNameOf(part)) return <ToolStep key={key} part={part} onOpenRun={onOpenRun} />;
        return null;
      })}
    </div>
  );
}

function ChatPane({ conversationId, initialMessages, token, canFillPrompt, onFillPrompt, onOpenRun, onFinished }) {
  const [input, setInput] = useState('');
  const listRef = useRef(null);
  const stickToBottomRef = useRef(true);
  const transport = useMemo(() => new DefaultChatTransport({
    api: `${API_BASE_URL}/studio-agent/chat`,
    headers: { Authorization: `Bearer ${token}` },
    // The server keeps the history; sending only the newest message keeps requests small.
    prepareSendMessagesRequest: ({ id, messages, trigger, messageId }) => ({
      body: { id, trigger, messageId, messages: messages.slice(-1) },
    }),
  }), [token]);

  const { messages, sendMessage, status, stop, error, clearError } = useChat({
    id: conversationId,
    messages: initialMessages,
    transport,
    onFinish: onFinished,
  });

  const promptFill = useMemo(
    () => ({ canFill: canFillPrompt, onFill: onFillPrompt }),
    [canFillPrompt, onFillPrompt],
  );
  const busy = status === 'submitted' || status === 'streaming';
  const lastMessage = messages.at(-1);
  const waitingForFirstToken = status === 'submitted' || (status === 'streaming' && lastMessage?.role !== 'assistant');

  useEffect(() => {
    const list = listRef.current;
    if (list && stickToBottomRef.current) list.scrollTop = list.scrollHeight;
  }, [messages, status]);

  function handleScroll() {
    const list = listRef.current;
    if (!list) return;
    stickToBottomRef.current = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
  }

  function submit(text) {
    const trimmed = text.trim();
    if (!trimmed || busy || trimmed.length > MAX_MESSAGE_CHARS) return;
    clearError();
    stickToBottomRef.current = true;
    sendMessage({ text: trimmed });
    setInput('');
  }

  function handleKeyDown(event) {
    // isComposing: Enter confirms an IME candidate (Chinese input) and must not send.
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit(input);
    }
  }

  const overLimit = input.length > MAX_MESSAGE_CHARS;

  return (
    <>
      <div className="agent-message-list" ref={listRef} onScroll={handleScroll}>
        {messages.length === 0 ? (
          <div className="agent-welcome">
            <span className="agent-welcome-icon"><Bot size={22} /></span>
            <strong>你好，我是 AI 导演</strong>
            <p>告诉我你想拍什么，我帮你梳理创意、选择任务类型和模型、写提示词、估算积分，也能查看任务进度。</p>
            <div className="agent-suggestions">
              {SUGGESTIONS.map((suggestion) => (
                <button key={suggestion} type="button" onClick={() => submit(suggestion)}>{suggestion}</button>
              ))}
            </div>
          </div>
        ) : null}
        <PromptFillContext.Provider value={promptFill}>
          {messages.map((message) => (
            <MessageItem key={message.id} message={message} onOpenRun={onOpenRun} />
          ))}
        </PromptFillContext.Provider>
        {waitingForFirstToken ? (
          <div className="agent-message assistant">
            <span className="agent-typing" aria-label="正在回复"><i /><i /><i /></span>
          </div>
        ) : null}
        {error ? (
          <div className="agent-error" role="alert">
            <AlertTriangle size={14} />
            <span>{describeError(error)}</span>
          </div>
        ) : null}
      </div>

      <form
        className="agent-composer"
        onSubmit={(event) => {
          event.preventDefault();
          submit(input);
        }}
      >
        <textarea
          aria-label="给 AI 导演发消息"
          placeholder="描述你的想法，Enter 发送，Shift + Enter 换行"
          rows={3}
          value={input}
          onChange={(event) => setInput(event.target.value)}
          onKeyDown={handleKeyDown}
        />
        <div className="agent-composer-footer">
          <small className={overLimit ? 'over' : ''}>
            {input.length > MAX_MESSAGE_CHARS * 0.8 ? `${input.length} / ${MAX_MESSAGE_CHARS}` : 'AI 生成内容仅供参考'}
          </small>
          {busy ? (
            <button className="agent-send stop" type="button" title="停止回复" aria-label="停止回复" onClick={stop}>
              <Square size={12} />
            </button>
          ) : (
            <button className="agent-send" type="submit" title="发送" aria-label="发送" disabled={!input.trim() || overLimit}>
              <ArrowUp size={16} />
            </button>
          )}
        </div>
      </form>
    </>
  );
}

function ConversationHistory({ conversations, loading, error, activeId, onSelect, onDelete }) {
  if (loading) return <p className="agent-history-state"><Loader2 className="spin" size={14} /> 正在读取对话...</p>;
  if (error) return <p className="agent-history-state error">{error}</p>;
  if (!conversations.length) return <p className="agent-history-state">还没有历史对话</p>;
  return (
    <ul className="agent-history-list">
      {conversations.map((conversation) => (
        <li key={conversation.id} className={conversation.id === activeId ? 'active' : ''}>
          <button type="button" className="agent-history-item" onClick={() => onSelect(conversation.id)}>
            <strong>{conversation.title}</strong>
            <small>{formatConversationTime(conversation.updatedAt)}</small>
          </button>
          <button
            type="button"
            className="agent-history-delete"
            aria-label={`删除对话：${conversation.title}`}
            title="删除对话"
            onClick={() => onDelete(conversation.id)}
          >
            <Trash2 size={13} />
          </button>
        </li>
      ))}
    </ul>
  );
}

export default function StudioAgentSidebar({ auth, open, onClose, canFillPrompt, onFillPrompt, onOpenRun }) {
  const tokenRef = useRef(auth?.token);
  useEffect(() => {
    tokenRef.current = auth?.token;
  }, [auth?.token]);
  const [conversation, setConversation] = useState(null);
  const [view, setView] = useState('chat');
  const [unavailable, setUnavailable] = useState('');
  const [conversations, setConversations] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState('');
  const initializedRef = useRef(false);

  const startNewConversation = useCallback(() => {
    const id = newConversationId();
    writeStored(CONVERSATION_STORAGE_KEY, id);
    setConversation({ id, messages: [] });
    setView('chat');
  }, []);

  const loadConversation = useCallback(async (id) => {
    const data = await apiRequest(`/studio-agent/conversations/${encodeURIComponent(id)}`, {
      authToken: tokenRef.current,
    });
    writeStored(CONVERSATION_STORAGE_KEY, id);
    setConversation({ id: data.id, messages: data.messages || [] });
    setView('chat');
  }, []);

  const refreshConversations = useCallback(async () => {
    setHistoryLoading(true);
    setHistoryError('');
    try {
      const list = await apiRequest('/studio-agent/conversations', { authToken: tokenRef.current });
      setConversations(list);
      setUnavailable('');
      return list;
    } catch (requestError) {
      if (requestError.status === 503) setUnavailable(requestError.message);
      setHistoryError(requestError.message);
      throw requestError;
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!open || initializedRef.current || !auth?.token) return;
    initializedRef.current = true;
    refreshConversations()
      .then(async () => {
        const storedId = readStored(CONVERSATION_STORAGE_KEY);
        if (!storedId) {
          startNewConversation();
          return;
        }
        try {
          await loadConversation(storedId);
        } catch {
          // The stored conversation was deleted or never sent; start fresh.
          startNewConversation();
        }
      })
      .catch(() => {
        startNewConversation();
      });
  }, [auth?.token, loadConversation, open, refreshConversations, startNewConversation]);

  async function openHistory() {
    setView('history');
    try {
      await refreshConversations();
    } catch {
      // The error is shown in the history view.
    }
  }

  async function selectConversation(id) {
    try {
      await loadConversation(id);
    } catch (requestError) {
      setHistoryError(requestError.message);
    }
  }

  async function deleteConversation(id) {
    try {
      await apiRequest(`/studio-agent/conversations/${encodeURIComponent(id)}`, {
        method: 'DELETE',
        authToken: tokenRef.current,
      });
      setConversations((current) => current.filter((item) => item.id !== id));
      if (conversation?.id === id) {
        writeStored(CONVERSATION_STORAGE_KEY, null);
        setConversation({ id: newConversationId(), messages: [] });
      }
    } catch (requestError) {
      setHistoryError(requestError.message);
    }
  }

  return (
    <aside className={`studio-agent-panel ${open ? 'open' : ''}`} aria-label="AI 导演" aria-hidden={!open}>
      <header className="agent-panel-header">
        {view === 'history' ? (
          <button type="button" className="agent-icon-button" title="返回对话" aria-label="返回对话" onClick={() => setView('chat')}>
            <ChevronLeft size={16} />
          </button>
        ) : (
          <span className="agent-panel-mark"><Bot size={16} /></span>
        )}
        <span className="agent-panel-title">
          <strong>{view === 'history' ? '历史对话' : 'AI 导演'}</strong>
          <small>{view === 'history' ? '选择一个对话继续' : 'DeepSeek 驱动的创作助手'}</small>
        </span>
        <div className="agent-panel-actions">
          {view === 'chat' ? (
            <button
              type="button"
              className="agent-icon-button"
              title="历史对话"
              aria-label="历史对话"
              onClick={openHistory}
              disabled={Boolean(unavailable)}
            >
              <History size={15} />
            </button>
          ) : null}
          <button
            type="button"
            className="agent-icon-button"
            title="新对话"
            aria-label="新对话"
            onClick={startNewConversation}
            disabled={Boolean(unavailable)}
          >
            <MessageSquarePlus size={15} />
          </button>
          <button type="button" className="agent-icon-button" title="收起" aria-label="收起 AI 导演" onClick={onClose}>
            <PanelRightClose size={15} />
          </button>
        </div>
      </header>

      {unavailable ? (
        <div className="agent-unavailable">
          <AlertTriangle size={18} />
          <strong>AI 导演暂不可用</strong>
          <p>{unavailable}</p>
        </div>
      ) : null}

      {!unavailable && view === 'history' ? (
        <div className="agent-history">
          <ConversationHistory
            conversations={conversations}
            loading={historyLoading}
            error={historyError}
            activeId={conversation?.id}
            onSelect={selectConversation}
            onDelete={deleteConversation}
          />
        </div>
      ) : null}

      {!unavailable && conversation ? (
        // Kept mounted while the history view is open so a reply in progress keeps streaming.
        <div className="agent-chat" hidden={view !== 'chat'}>
          <ChatPane
            key={conversation.id}
            conversationId={conversation.id}
            initialMessages={conversation.messages}
            token={auth?.token}
            canFillPrompt={canFillPrompt}
            onFillPrompt={onFillPrompt}
            onOpenRun={onOpenRun}
            onFinished={() => writeStored(CONVERSATION_STORAGE_KEY, conversation.id)}
          />
        </div>
      ) : null}

      {!unavailable && view === 'chat' && !conversation ? (
        <p className="agent-history-state"><Loader2 className="spin" size={14} /> 正在准备...</p>
      ) : null}
    </aside>
  );
}
