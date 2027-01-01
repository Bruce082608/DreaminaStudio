import { createContext, memo, useContext, useState } from 'react';
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Check, Copy, WandSparkles } from 'lucide-react';
import { PromptFillContext } from '../utils/promptFill';

function textOf(node) {
  if (node == null || typeof node === 'boolean') return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(textOf).join('');
  return textOf(node.props?.children);
}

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

function sanitizeMarkdownHref(rawHref) {
  if (!rawHref || typeof rawHref !== 'string') return '';
  const trimmed = rawHref.trim();
  if (!trimmed) return '';
  if (trimmed.startsWith('#') || (trimmed.startsWith('/') && !trimmed.startsWith('//'))) {
    return trimmed;
  }
  try {
    const parsed = new URL(trimmed, 'https://dreamina.invalid');
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:' || parsed.protocol === 'mailto:') {
      return trimmed;
    }
  } catch {
    return '';
  }
  return '';
}

const OutputContext = createContext(null);

function MarkdownLink({ href, children }) {
  const render = useContext(OutputContext);
  if (render && href?.startsWith('agent-file:')) return render(href.slice(11), children, false);
  const safeHref = sanitizeMarkdownHref(href);
  if (!safeHref) return <span>{children}</span>;
  return <a href={safeHref} target="_blank" rel="noopener noreferrer ugc">{children}</a>;
}

function MarkdownImage({ src, alt }) {
  const render = useContext(OutputContext);
  if (render && src?.startsWith('agent-file:')) return render(src.slice(11), alt, true);
  return null;
}

const MARKDOWN_COMPONENTS = {
  pre: ({ children }) => <PromptBlock>{children}</PromptBlock>,
  a: MarkdownLink,
  img: MarkdownImage,
};
const REMARK_PLUGINS = [remarkGfm];
const DISALLOWED_ELEMENTS = ['img'];

const AgentMarkdown = memo(function AgentMarkdown({ text, outputs }) {
  return (
    <div className="agent-markdown">
      <OutputContext.Provider value={outputs?.render}>
        <ReactMarkdown
          remarkPlugins={REMARK_PLUGINS}
          components={MARKDOWN_COMPONENTS}
          urlTransform={outputs?.transform || defaultUrlTransform}
          disallowedElements={outputs ? undefined : DISALLOWED_ELEMENTS}
        >
          {text}
        </ReactMarkdown>
      </OutputContext.Provider>
    </div>
  );
});

export default AgentMarkdown;
