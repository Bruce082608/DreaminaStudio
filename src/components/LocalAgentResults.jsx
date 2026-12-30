import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { defaultUrlTransform } from 'react-markdown';
import { Check, CodeXml, Copy, Download, FileText, ImageIcon, Loader2, Music, PlayCircle, X } from 'lucide-react';
import { isRealDesktopHost, registerNativeBackHandler, saveNativeMedia } from '../utils/nativeBridge';
import { saveDownloadBlob } from '../utils/historyDownloads';
import { formatAssetSize } from '../utils/assetLibrary';
import AgentMarkdown from './AgentMarkdown';
import ImagePreviewDialog from './ImagePreviewDialog';
import '../styles/local-agent-results.css';

function previewKind(mime) {
  if (mime === 'text/html') return 'html';
  if (mime === 'text/plain') return 'text';
  if (mime.startsWith('image/')) return 'image';
  if (mime.startsWith('video/')) return 'video';
  if (mime.startsWith('audio/')) return 'audio';
  return 'download';
}
const icons = { image: ImageIcon, video: PlayCircle, audio: Music, html: CodeXml, text: FileText, download: Download };

async function download(blob, name) {
  if (isRealDesktopHost()) return saveNativeMedia({ blob, filename: name });
  // Do not create a same-origin text/html blob URL for an untrusted document.
  saveDownloadBlob(blob.type === 'text/html' ? blob.slice(0, blob.size, 'application/octet-stream') : blob, name);
}

function HtmlPreview({ html, name }) {
  const ref = useRef(null);
  const [nonce] = useState(() => crypto.randomUUID());
  const [failed, setFailed] = useState(false);
  useLayoutEffect(() => {
    const timer = setTimeout(() => setFailed(true), 8000);
    const receive = (event) => {
      if (event.source !== ref.current?.contentWindow || event.origin !== 'null'
        || event.data?.type !== 'agent-file-ready' || event.data.nonce !== nonce) return;
      clearTimeout(timer);
      window.removeEventListener('message', receive);
      // Sandboxed documents have no targetable origin. Bind to this frame and handshake.
      event.source.postMessage({ nonce, html }, '*');
    };
    window.addEventListener('message', receive);
    return () => { clearTimeout(timer); window.removeEventListener('message', receive); };
  }, [html, nonce]);
  if (failed) return <p role="alert">隔离预览未能启动，请下载 HTML 后在本机打开。</p>;
  return <iframe ref={ref} src={`/agent-preview.html#${nonce}`} title={name} sandbox="allow-scripts" referrerPolicy="no-referrer" />;
}

function FilePreview({ file, kind, result, onClose, onSave }) {
  const dialog = useRef(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState('');
  useLayoutEffect(() => {
    const node = dialog.current;
    node.showModal();
    return () => node.close();
  }, []);
  useEffect(() => registerNativeBackHandler(() => { onClose(); return true; }), [onClose]);
  function cannotPlay() { setError('浏览器无法播放这种格式，请下载原文件后查看。'); }
  async function copy() {
    try { await navigator.clipboard.writeText(result.text); setCopied(true); }
    catch { setError('复制失败，请手动选择文字复制。'); }
  }
  return createPortal(
    <dialog className={`agent-result-dialog is-${kind}`} aria-label={file.name} ref={dialog}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <header>
        <strong title={file.name}>{file.name}</strong><small>{formatAssetSize(result.blob.size)}</small>
        {kind === 'text' && <button type="button" onClick={copy}>{copied ? <Check size={15} /> : <Copy size={15} />}{copied ? '已复制' : '复制'}</button>}
        <button type="button" onClick={onSave}><Download size={15} />下载</button>
        <button type="button" aria-label="关闭文件预览" onClick={onClose}><X size={18} /></button>
      </header>
      {error && <p role="alert">{error}</p>}
      {kind === 'html' && <HtmlPreview html={result.text} name={file.name} />}
      {kind === 'text' && <pre tabIndex={0}>{result.text}</pre>}
      {kind === 'video' && <video src={result.url} controls playsInline autoPlay onError={cannotPlay} />}
      {kind === 'audio' && <audio src={result.url} controls autoPlay onError={cannotPlay} />}
    </dialog>, document.body,
  );
}

function FileLink({ itemId, file, inline, children, read }) {
  const kind = previewKind(file.mime);
  const Icon = icons[kind];
  const image = inline && file.inline && kind === 'image';
  const [result, setResult] = useState(null);
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState('');
  const [open, setOpen] = useState(false);
  const host = useRef(null);
  const stage = useRef(null);
  const pending = useRef(null);
  const readRef = useRef(read);
  useLayoutEffect(() => { readRef.current = read; }, [read]);

  const load = useCallback(async (preview) => {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setProgress(0);
    setError('');
    try {
      const blob = await readRef.current(itemId, file, controller.signal,
        (offset, size) => setProgress(Math.round(offset * 100 / Math.max(1, size))));
      controller.signal.throwIfAborted();
      if (kind === 'download') {
        await download(blob, file.name);
        return;
      }
      if (kind === 'text' || kind === 'html') {
        if (blob.size > 12 * 1024 * 1024) {
          if (preview) await download(blob, file.name);
          setError('文件较大，已改为下载。');
          return;
        }
        const text = await blob.text();
        controller.signal.throwIfAborted();
        setResult({ blob, text });
      } else setResult({ blob, url: URL.createObjectURL(blob) });
      if (preview) setOpen(true);
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause.message || '读取失败，请重试。');
    } finally {
      if (pending.current === controller) {
        pending.current = null;
        setProgress(null);
      }
    }
  }, [itemId, file, kind]);

  useEffect(() => () => { pending.current?.abort(); pending.current = null; }, []);
  useEffect(() => () => { if (result?.url) URL.revokeObjectURL(result.url); }, [result]);
  useEffect(() => {
    if (!image || result || error || !host.current) return undefined;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) { observer.disconnect(); void load(false); }
    });
    observer.observe(host.current);
    return () => observer.disconnect();
  }, [image, result, error, load]);

  function save() {
    download(result.blob, file.name).catch((cause) => setError(cause.message || '保存失败，请重试。'));
  }
  function close() {
    setOpen(false);
    if (!image) setResult(null);
  }
  const label = children || file.name;
  return (
    <span ref={host} className={`agent-result${image ? ' is-inline' : ''}`}>
      {image && result ? (
        <>
          <button type="button" className="agent-result-picture" onClick={() => setOpen(true)} title="放大预览">
            <img src={result.url} alt={label} onError={() => { setResult(null); setError('图片无法解码。'); }} />
          </button>
          <button className="agent-result-save" type="button" onClick={save} aria-label={`下载 ${file.name}`} title="下载原图"><Download size={16} /></button>
        </>
      ) : (
        <button type="button" className="agent-result-link" title={file.name} disabled={progress != null}
          onClick={() => load(true)}>
          {progress == null ? <Icon size={16} /> : <Loader2 size={16} className="spin" />}
          <span>{label}</span>{progress != null && <small>{progress}%</small>}
        </button>
      )}
      {progress != null && <button type="button" className="agent-result-abort" aria-label="取消读取" onClick={() => pending.current?.abort()}><X size={14} /></button>}
      {error && <small role="alert">{error}</small>}
      {open && result && (kind === 'image' ? (
        <ImagePreviewDialog title={file.name} stageRef={stage} onClose={close}><img src={result.url} alt={file.name} /></ImagePreviewDialog>
      ) : <FilePreview file={file} kind={kind} result={result} onClose={close} onSave={save} />)}
    </span>
  );
}

function normalized(url) {
  try { return decodeURI(url).replaceAll('\\', '/'); } catch { return url; }
}

export default function LocalAgentResults({ item, read, supported }) {
  const files = item.files || [];
  let text = item.text;
  for (const { href } of files) {
    if (/\s/.test(href)) text = text.replaceAll(`](${href})`, () => `](<${href}>)`);
  }
  const outputs = {
    transform(url, key) {
      if (key !== 'src' && key !== 'href') return defaultUrlTransform(url);
      const dest = normalized(url);
      const file = files.find((entry) => normalized(entry.href) === dest);
      if (file) return 'agent-file:' + file.id;
      if (/^(?:file:|sandbox:|[a-z]:[\\/]|\/(?:Users|home|mnt|tmp|private|var)\/)/i.test(dest)) return 'agent-file:unavailable';
      return defaultUrlTransform(url);
    },
    render(id, children, inline) {
      const file = files.find((entry) => entry.id === id);
      if (!file) return <span className="agent-result-unavailable">{children}（{supported ? '文件未开放' : '请更新本机桥接至 1.4'}）</span>;
      return <FileLink key={file.id} file={file} itemId={item.id} inline={inline} read={read}>{children}</FileLink>;
    },
  };
  return <AgentMarkdown text={text} outputs={outputs} />;
}
