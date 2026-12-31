import { useEffect, useState } from 'react';
import { Check, ChevronLeft, Coins, Copy, Download, KeyRound, Laptop, Loader2, PlugZap, ShieldQuestionMark } from 'lucide-react';
import { API_BASE_URL, apiRequest } from '../utils/api';
import { desktopGetServerConfig, isRealDesktopHost } from '../utils/desktopBridge';
import {
  browserKey, connectCommand, createBrowserKey, detectPlatform, folderName, launchUrl, saveBrowserKey, START_COMMAND, windowsAssistant,
} from '../utils/localAgent';

const PAIRING_POLL_MS = 1500;
const PLATFORMS = [{ id: 'windows', label: 'Windows' }, { id: 'unix', label: 'macOS / Linux' }];

export function CopyButton({ text, label = '复制' }) {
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

async function connectionUrls() {
  // The desktop app serves this page from a local proxy. Pair with the real site.
  const server = isRealDesktopHost() ? await desktopGetServerConfig() : null;
  const siteUrl = server?.serverUrl?.replace(/\/+$/, '') || window.location.origin;
  const apiUrl = server ? `${siteUrl}${server.apiPrefix ?? '/api'}` : new URL(API_BASE_URL, window.location.origin).href;
  return { siteUrl, apiUrl };
}

function WindowsAssistant({ offer }) {
  const [result, setResult] = useState('');
  const [error, setError] = useState('');
  const code = offer && `${offer.code}.${offer.key}`;
  async function download() {
    setError('');
    try {
      const script = windowsAssistant(offer || await connectionUrls(), Boolean(offer));
      if (code) {
        try { await navigator.clipboard.writeText(code); setResult('copied'); }
        catch { setResult('manual'); }
      }
      const link = document.createElement('a');
      link.href = URL.createObjectURL(new Blob([script], { type: 'application/octet-stream' }));
      link.download = 'Dreamina-Agent-Setup.cmd';
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    } catch (cause) {
      setError(cause.message);
    }
  }
  return (
    <div className="local-agent-assistant">
      <button type="button" className="local-agent-primary" onClick={download}>
        <Download size={15} />{offer ? '复制授权码并下载助手' : '下载连接助手'}
      </button>
      {result === 'manual' ? (
        <input className="local-agent-copy-fallback" aria-label="请手动复制授权码" value={code} readOnly
          autoFocus onFocus={(event) => event.target.select()} />
      ) : null}
      <p role="status">{offer
        ? `${result === 'manual' ? '请手动复制上方授权码。' : result ? '授权码已复制。' : ''}双击下载的 .cmd 文件，在弹窗粘贴授权码并确认。`
        : '在已配对的电脑上双击下载的 .cmd 文件，即可更新并重新连接。'}
        助手会为当前 Windows 用户设置网页快捷启动，需要 Node.js 22 或更高版本。</p>
      {error ? <p className="local-agent-problem" role="alert">{error}</p> : null}
    </div>
  );
}

export function ConnectGuide({ token, userId, reconnecting, onConnected, onCancel }) {
  const [full, setFull] = useState(false);
  const [quick, setQuick] = useState(true);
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
      const urls = await connectionUrls();
      const pairing = await apiRequest('/local-agent/pairings', { method: 'POST', authToken: token,
        requestPolicy: { requestLabel: '获取连接命令', timeoutMs: 12000 } });
      const lifetime = Number(pairing.expiresIn) || 600;
      setSeconds(lifetime);
      const next = { ...pairing, expiresAt: Date.now() + lifetime * 1000, key: createBrowserKey(), ...urls };
      if (!next.code) throw new Error('未能获取授权码，请重新连接。');
      connectCommand({ ...next, platform, quick });
      setOffer(next);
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
          try {
            saveBrowserKey(userId, bridgeId, offer.key);
          } catch {
            setError('浏览器禁止了本地存储，无法保存授权。请允许此网站保存数据后重新连接。');
            setOffer(null);
            return;
          }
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

  const command = offer ? connectCommand({ platform, ...offer, quick }) + (full ? ' --default-full-access' : '') : '';
  const assistant = platform === 'windows' && quick && !full;
  return (
    <div className="local-agent-guide">
      {onCancel ? <button type="button" className="local-agent-back" onClick={onCancel}><ChevronLeft size={14} />返回</button> : null}
      <div className={offer ? 'local-connect-intro' : 'local-connect-intro is-start'}>
        <h2>{reconnecting ? '授权这个浏览器' : '连接本机 Agent'}</h2>
        <p>{reconnecting
          ? '这台电脑已配对。只需在那台电脑上授权一次，即可在当前浏览器使用。'
          : '首次使用本机模型，请先连接电脑。连接后可在「导演模型」里选择已安装的 Codex、Claude Code 或 DeepSeek Harness。'}</p>
      </div>
      {!offer ? (
        <>
          {expired ? <p className="local-agent-hint">上一个连接码已过期。</p> : null}
          <p>首次连接需要 Node.js 22 或更高版本。设置快捷启动后，Windows 可从网页重连，其他系统可双击启动文件。</p>
          <button type="button" className="local-agent-primary" disabled={busy} onClick={requestCode}>
            {busy ? <Loader2 className="spin" size={14} /> : <Laptop size={14} />}开始连接
          </button>
        </>
      ) : (
        <>
          <div className="local-agent-tabs" role="group" aria-label="电脑系统">
            {PLATFORMS.map(({ id, label }) => (
              <button key={id} type="button" aria-pressed={platform === id} onClick={() => setPlatform(id)}>{label}</button>
            ))}
          </div>
          {assistant ? <WindowsAssistant offer={offer} /> : null}
          <details className="local-agent-setup" key={platform} open={platform !== 'windows' || !assistant}>
            <summary>终端连接与高级设置</summary>
            <label className="local-agent-memory">
              <input type="checkbox" checked={quick} onChange={(e) => setQuick(e.target.checked)} />
              {platform === 'windows' ? '启用网页快捷启动' : '保存可双击的启动文件到个人目录'}
            </label>
            <label className="local-agent-memory">
              <input type="checkbox" checked={full} onChange={(e) => setFull(e.target.checked)} />
              记住完全访问（可读写本机文件、联网和执行命令）
            </label>
            <div className="local-agent-command">
              <code>{command}</code>
              <CopyButton text={command} label="复制命令" />
            </div>
            <p>在{platform === 'windows' ? ' PowerShell ' : '终端'}中粘贴并运行。{quick ? '连接成功后可以关闭窗口，网页点「断开」即可退出。' : '请保持窗口打开。'}</p>
          </details>
          <p className="local-agent-waiting"><Loader2 className="spin" size={13} />等待电脑连接，授权码剩余
            <time>{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}</time>
          </p>
        </>
      )}
      {error ? <p className="local-agent-problem" role="alert">{error}</p> : null}
      <ul className="local-agent-notes">
        <li><KeyRound size={15} />授权码和连接命令仅供本机使用，请勿分享。</li>
        <li><ShieldQuestionMark size={15} />启用完全访问后，Agent 可以直接操作电脑，无需逐次确认。</li>
        <li><Coins size={15} />聊天使用本机账号，调用站内付费功能会消耗积分。</li>
      </ul>
    </div>
  );
}

export function Reconnect({ bridge, userId, refresh, onPair, device, agentIcon }) {
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState('');
  const [upgrade, setUpgrade] = useState('');
  const windows = bridge.platform === 'win32';
  const quick = bridge.quickStart ?? device.quickStart;
  const canLaunch = windows && detectPlatform() === 'windows' && quick !== false;
  const folder = device.folders?.[device.agent];
  const platform = windows ? 'windows' : 'unix';
  useEffect(() => {
    let cancelled = false;
    connectionUrls().then((urls) => connectCommand({ ...urls, platform }))
      .then((value) => { if (!cancelled) setUpgrade(value); })
      .catch((cause) => { if (!cancelled) setError(cause.message); });
    return () => { cancelled = true; };
  }, [platform]);
  useEffect(() => {
    if (!waiting) return undefined;
    const controller = new AbortController();
    const check = setInterval(() => refresh(controller.signal), 2000);
    const timeout = setTimeout(() => {
      setWaiting(false);
      setError('还没收到电脑响应。请确认已允许打开应用，或使用下方启动文件和连接助手。');
    }, 15000);
    return () => { controller.abort(); clearInterval(check); clearTimeout(timeout); };
  }, [waiting, refresh]);
  async function launch() {
    setError('');
    try {
      const url = await launchUrl(browserKey(userId, bridge.id), bridge.id);
      setWaiting(true);
      window.location.assign(url);
    } catch (cause) {
      setWaiting(false);
      setError(cause.message);
    }
  }
  return (
    <div className="local-agent-offline">
      <h2>已断开连接</h2>
      <p>配对和本机配置已保留。重新连接后可继续之前的对话。</p>
      {device.name ? <div className="local-agent-saved" title={folder}>
        {agentIcon}{device.name}
        {folder ? <span> · {folderName(folder)}</span> : null}
      </div> : null}
      {canLaunch ? (
        <button type="button" className="local-agent-primary" disabled={waiting} onClick={launch}>
          {waiting ? <Loader2 size={14} className="spin" /> : <PlugZap size={15} />}
          {waiting ? '等待本机响应…' : '重新连接'}
        </button>
      ) : null}
      {error ? <p className="local-agent-problem" role="alert">{error}</p> : null}
      {quick !== false ? (
        <p>{canLaunch ? '请在浏览器提示时允许打开应用。也可以' : '请'}在「{bridge.name}」的用户目录中双击
          <strong>{windows ? ' Dreamina Agent.cmd' : ' Dreamina Agent.command'}</strong>。</p>
      ) : <p>设置一次快捷启动，以后{windows ? '可直接在网页重连' : '双击启动文件就能连接'}。</p>}
      <details className="local-agent-setup" open={quick === false}>
        <summary>{quick === false ? '设置快捷启动' : '更新或修复连接'}</summary>
        {windows ? <WindowsAssistant /> : null}
        {upgrade ? (
          <>
            <p>{windows ? '也可在 PowerShell 运行' : '在终端运行'}一次下方命令，保留已有授权。</p>
            <div className="local-agent-command"><code>{upgrade}</code><CopyButton text={upgrade} label="复制命令" /></div>
          </>
        ) : null}
        <p>仅启动已安装的脚本</p>
        <div className="local-agent-command"><code>{START_COMMAND}</code><CopyButton text={START_COMMAND} label="复制启动命令" /></div>
      </details>
      <button type="button" className="local-agent-link" onClick={onPair}>重新授权这个浏览器</button>
    </div>
  );
}
