import { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, Globe, Loader2, Monitor, RefreshCw, Server, Smartphone, Wifi, X } from 'lucide-react';
import usePresence from '../hooks/usePresence';
import { beginServerChange, resumeIfUnchanged } from '../utils/desktopSession';
import { clearStoredAuth } from '../utils/session';
import {
  getDefaultServerPresets,
  getServerConfig,
  isNativeDesktop,
  probeServer,
  registerNativeBackHandler,
  setServerConfig,
  showNativeToast,
} from '../utils/nativeBridge';
import '../styles/server-sheet.css';

export default function ServerConfigSheet({ open, onClose, onSaved }) {
  const sheetRef = useRef(null);
  const sheet = usePresence(open, sheetRef);
  if (!sheet.rendered) return null;
  return (
    <ServerConfigSheetDialog
      open={open}
      closing={sheet.closing}
      state={sheet.state}
      sheetRef={sheetRef}
      onClose={onClose}
      onSaved={onSaved}
    />
  );
}

function ServerConfigSheetDialog({ open, closing, state, sheetRef, onClose, onSaved }) {
  const titleId = useId();
  const [presets, setPresets] = useState(getDefaultServerPresets);
  const [serverUrl, setServerUrl] = useState('https://dreamer3.com');
  const [apiPrefix, setApiPrefix] = useState('/api');
  const [savedUrl, setSavedUrl] = useState('https://dreamer3.com');
  const [probing, setProbing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [probeStatus, setProbeStatus] = useState(null);
  const [error, setError] = useState('');
  const selection = useRef(0);

  useEffect(() => {
    let active = true;
    getServerConfig()
      .then((cfg) => {
        if (!active || !cfg || selection.current) return;
        if (cfg.serverUrl) {
          setServerUrl(cfg.serverUrl);
          setSavedUrl(cfg.serverUrl);
        }
        if (typeof cfg.apiPrefix === 'string') setApiPrefix(cfg.apiPrefix);
        if (Array.isArray(cfg.presets) && cfg.presets.length) setPresets(cfg.presets);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!open) return undefined;
    const removeBack = registerNativeBackHandler(() => {
      onClose();
      return true;
    });
    const onKeyDown = (event) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      removeBack();
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [open, onClose]);

  function applyPreset(preset) {
    selection.current++;
    setProbing(false);
    setServerUrl(preset.serverUrl);
    setApiPrefix(preset.apiPrefix);
    setProbeStatus(null);
    setError('');
  }

  async function handleProbe() {
    const candidate = serverUrl.trim();
    if (!candidate || probing) return;
    const revision = ++selection.current;
    setProbing(true);
    setError('');
    setProbeStatus(null);
    try {
      const result = await probeServer(candidate);
      if (selection.current !== revision) return;
      setServerUrl(result.serverUrl || candidate);
      if (typeof result.apiPrefix === 'string') setApiPrefix(result.apiPrefix);
      setProbeStatus({
        ok: Boolean(result.ok),
        text: result.message || (result.ok ? '连接正常' : '连接失败'),
      });
    } catch (cause) {
      if (selection.current === revision) setError(cause?.message || '无法检测服务器连接');
    } finally {
      if (selection.current === revision) setProbing(false);
    }
  }

  async function handleSave(event) {
    event.preventDefault();
    const candidate = serverUrl.trim();
    if (!candidate || saving || probing) return;
    setSaving(true);
    setError('');
    try {
      // Auto-probe when saving a custom address so direct FastAPI vs Nginx /api prefix is detected cleanly.
      let resolvedUrl = candidate;
      let resolvedPrefix = apiPrefix;
      const matchedPreset = presets.find((item) => item.serverUrl === candidate);
      if (matchedPreset) {
        resolvedPrefix = matchedPreset.apiPrefix;
      } else {
        try {
          const probe = await probeServer(candidate);
          if (probe?.ok) {
            resolvedUrl = probe.serverUrl;
            resolvedPrefix = probe.apiPrefix;
          }
        } catch {
          // Allow saving even when offline; normalize on native side.
        }
      }
      const requested = { serverUrl: resolvedUrl, apiPrefix: resolvedPrefix };
      beginServerChange(requested);
      let next;
      try {
        next = await setServerConfig(requested);
      } catch (cause) {
        // A lost RPC reply can follow a successful host-side switch.
        const actual = await getServerConfig().catch(() => null);
        if (resumeIfUnchanged(actual)) throw cause;
      }
      if (!resumeIfUnchanged(next)) {
        clearStoredAuth();
        window.location.reload();
        return;
      }
      setSavedUrl(next.serverUrl);
      await showNativeToast(`已切换服务器：${next.serverUrl}`);
      onSaved?.(next);
      onClose();
    } catch (cause) {
      setError(cause?.message || '保存服务器配置失败');
    } finally {
      setSaving(false);
    }
  }

  return createPortal(
    <div
      className="server-sheet-backdrop"
      data-state={state}
      inert={closing || undefined}
      onClick={(event) => {
        if (event.target === event.currentTarget && !closing) onClose();
      }}
    >
      <section ref={sheetRef} className="server-sheet" data-state={state} role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <div className="server-sheet-handle" aria-hidden="true" />
        <header className="server-sheet-header">
          <div>
            <span className="server-sheet-eyebrow"><Server size={13} />后端服务配置</span>
            <h2 id={titleId}>切换梦之镜服务器</h2>
          </div>
          <button type="button" className="server-sheet-close" aria-label="关闭服务器配置" onClick={onClose}>
            <X size={19} />
          </button>
        </header>

        <form className="server-sheet-body" onSubmit={handleSave}>
          <p>切换服务器后需要重新登录，草稿保留在原服务器对应的本地空间。</p>
          <div className="server-sheet-presets" role="group" aria-label="预设服务器">
            {presets.map((preset) => {
              const selected = serverUrl.trim().replace(/\/+$/, '') === preset.serverUrl;
              const Icon = preset.id === 'production' ? Globe : (isNativeDesktop() ? Monitor : Smartphone);
              return (
                <button
                  key={preset.id}
                  type="button"
                  className={`server-preset-card ${selected ? 'is-selected' : ''}`}
                  disabled={saving}
                  onClick={() => applyPreset(preset)}
                >
                  <span className="server-preset-icon"><Icon size={17} /></span>
                  <span className="server-preset-copy">
                    <strong>{preset.label}</strong>
                    <small>{preset.serverUrl}</small>
                  </span>
                  {selected ? <Check size={16} className="server-preset-check" /> : null}
                </button>
              );
            })}
          </div>

          <label className="server-sheet-field">
            <span>自定义服务器地址</span>
            <input
              type="url"
              inputMode="url"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              placeholder="https://dreamer3.com 或 http://192.168.1.100:8000"
              value={serverUrl}
              disabled={saving}
              onChange={(event) => {
                selection.current++;
                setProbing(false);
                setServerUrl(event.target.value);
                setProbeStatus(null);
                setError('');
              }}
            />
            <small>
              {isNativeDesktop()
                ? '支持线上域名、本机后端 (127.0.0.1:8000) 或局域网服务器地址；系统会自动识别是否需要 /api 前缀。'
                : '支持线上域名、模拟器地址 (10.0.2.2:8000) 或同一局域网电脑 IP；系统会自动识别是否需要 /api 前缀。'}
            </small>
          </label>

          {probeStatus ? (
            <p className={`server-sheet-status ${probeStatus.ok ? 'is-ok' : 'is-error'}`} role="status">
              <Wifi size={15} />
              <span>{probeStatus.text}</span>
            </p>
          ) : null}

          {error ? (
            <p className="server-sheet-status is-error" role="alert">
              <span>{error}</span>
            </p>
          ) : null}

          <div className="server-sheet-actions">
            <button type="button" className="server-sheet-secondary" disabled={saving || probing || !serverUrl.trim()} onClick={handleProbe}>
              {probing ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} />}
              {probing ? '检测中...' : '测试连接'}
            </button>
            <button type="submit" className="server-sheet-primary" disabled={saving || probing || !serverUrl.trim()}>
              {saving ? <Loader2 size={15} className="spin" /> : <Check size={15} />}
              {saving ? '保存中...' : savedUrl === serverUrl.trim() ? '确认使用' : '保存并切换'}
            </button>
          </div>
        </form>
      </section>
    </div>,
    document.body,
  );
}
