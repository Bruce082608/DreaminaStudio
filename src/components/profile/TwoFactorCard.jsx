import { useEffect, useId, useState } from 'react';
import { Copy, Check, Loader2, ShieldAlert, ShieldCheck } from 'lucide-react';
import { apiRequest } from '../../utils/api';
import { ProfileSection, SettingRow, StatusLine } from './ProfileParts';

function AuthenticatorCode({ uri }) {
  const [image, setImage] = useState('');
  useEffect(() => {
    let active = true;
    // An otpauth URI contains the binding secret. Encode it on this device.
    import('qrcode').then(({ default: qr }) => qr.toDataURL(uri, { width: 320, margin: 4 }))
      .then(url => { if (active) setImage(url); })
      .catch(() => { /* Manual entry remains available below. */ });
    return () => { active = false; };
  }, [uri]);
  return image ? (
    <SettingRow label="扫描二维码" hint="用验证器扫描，或手动输入下方密钥。请勿分享此页截图。">
      <img className="profile-authenticator-code" src={image} alt="用于绑定验证器的二维码" />
    </SettingRow>
  ) : null;
}

export default function TwoFactorCard({ auth, id, onAuthUpdated }) {
  const fieldId = useId();
  const token = auth?.token;
  const [mfaState, setMfaState] = useState(null);
  const [setupData, setSetupData] = useState(null);
  const [enableCode, setEnableCode] = useState('');
  const [showDisable, setShowDisable] = useState(false);
  const [disablePassword, setDisablePassword] = useState('');
  const [disableCode, setDisableCode] = useState('');
  const [copiedField, setCopiedField] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);
  const [reload, setReload] = useState(0);
  const loading = Boolean(token && mfaState?.loadedToken !== token && !status?.errorLoad);

  useEffect(() => {
    if (!token) return undefined;
    let cancelled = false;
    apiRequest('/auth/me/mfa', { authToken: token, cache: 'no-store', requestPolicy: { timeoutMs: 12000 } })
      .then((data) => {
        if (!cancelled) {
          setMfaState({ ...data, loadedToken: token });
          setStatus(current => current?.errorLoad ? null : current);
        }
      })
      .catch((error) => {
        if (!cancelled) {
          setStatus({ tone: 'error', text: error.message, errorLoad: true });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [token, reload]);

  async function copyText(field, text) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedField(field);
      window.setTimeout(() => setCopiedField((prev) => (prev === field ? '' : prev)), 2000);
    } catch {
      setStatus({ tone: 'error', text: '无法复制到剪贴板，请手动选中复制。' });
    }
  }

  async function handleStartSetup() {
    setBusy(true);
    setStatus(null);
    try {
      const data = await apiRequest('/auth/me/mfa/setup', { method: 'POST', authToken: token });
      setSetupData(data);
      setEnableCode('');
    } catch (error) {
      setStatus({ tone: 'error', text: error.message });
    } finally {
      setBusy(false);
    }
  }

  async function handleEnable(event) {
    event.preventDefault();
    if (busy || !/^\d{6}$/.test(enableCode)) return;
    setBusy(true);
    setStatus(null);
    try {
      const nextAuth = await apiRequest('/auth/me/mfa/enable', {
        method: 'POST',
        authToken: token,
        body: JSON.stringify({ code: enableCode.trim() }),
      });
      onAuthUpdated(nextAuth);
      setSetupData(null);
      setEnableCode('');
      setMfaState((prev) => ({ ...(prev || {}), enabled: true, recoveryRemaining: setupData.recoveryCodes.length }));
      setStatus({ tone: 'success', text: '两步验证已开启，请妥善保存备用恢复码' });
    } catch (error) {
      setStatus({ tone: 'error', text: error.message });
    } finally {
      setBusy(false);
    }
  }

  async function handleDisable(event) {
    event.preventDefault();
    if (!disablePassword || !disableCode.trim()) return;
    setBusy(true);
    setStatus(null);
    try {
      const nextAuth = await apiRequest('/auth/me/mfa/disable', {
        method: 'POST',
        authToken: token,
        body: JSON.stringify({ password: disablePassword, code: disableCode.trim() }),
      });
      onAuthUpdated(nextAuth);
      setShowDisable(false);
      setDisablePassword('');
      setDisableCode('');
      setMfaState((prev) => ({ ...(prev || {}), enabled: false, recoveryRemaining: 0 }));
      setStatus({ tone: 'success', text: '两步验证已关闭，其余设备登录态已注销' });
    } catch (error) {
      setStatus({ tone: 'error', text: error.message });
    } finally {
      setBusy(false);
    }
  }

  const enabled = Boolean(mfaState?.enabled);
  const ids = {
    enableCode: `${fieldId}-enable-code`,
    disablePass: `${fieldId}-disable-password`,
    disableCode: `${fieldId}-disable-code`,
  };

  return (
    <ProfileSection
      description="绑定支持 TOTP 的身份验证器（如 Google Authenticator、1Password、Microsoft Authenticator），登录时需额外输入 6 位动态码。"
      id={id}
      title="两步验证（2FA）"
    >
      {loading ? (
        <p className="profile-loading"><Loader2 className="spin" size={15} />正在读取两步验证状态</p>
      ) : null}

      {status?.errorLoad ? (
        <button className="profile-secondary" type="button" onClick={() => {
          setStatus(null);
          setReload(value => value + 1);
        }}>重新读取两步验证状态</button>
      ) : null}

      {!loading && !status?.errorLoad && !enabled && !setupData ? (
        <div className="profile-2fa-panel">
          <SettingRow
            hint={mfaState?.requiredForRole ? '当前站点策略要求管理员账户必须开启两步验证。' : '建议开启以防止密码泄露导致账号或生成记录被盗用。'}
            label="当前状态"
          >
            <div className="profile-readonly">
              <span>{mfaState?.requiredForRole ? <ShieldAlert size={15} /> : null} 未开启</span>
              <button className="profile-secondary" disabled={busy} onClick={handleStartSetup} type="button">
                {busy ? <Loader2 className="spin" size={14} /> : <ShieldCheck size={14} />}
                开启两步验证
              </button>
            </div>
          </SettingRow>
        </div>
      ) : null}

      {!loading && !status?.errorLoad && !enabled && setupData ? (
        <form className="profile-2fa-setup" onSubmit={handleEnable}>
          <AuthenticatorCode uri={setupData.otpauthUri} />
          <SettingRow hint="在验证器中选择手动添加，使用此密钥。" label="绑定密钥">
            <div className="profile-readonly">
              <code>{setupData.secret}</code>
              <button className="profile-secondary" type="button" onClick={() => copyText('secret', setupData.secret)}>
                {copiedField === 'secret' ? <Check size={14} /> : <Copy size={14} />}
                {copiedField === 'secret' ? '已复制' : '复制密钥'}
              </button>
            </div>
          </SettingRow>
          <SettingRow hint="可复制链接到支持导入 otpauth URI 的密码管理器中。" label="验证器链接">
            <div className="profile-readonly">
              <input readOnly value={setupData.otpauthUri} aria-label="验证器导入链接" onFocus={(event) => event.target.select()} />
              <button className="profile-secondary" type="button" onClick={() => copyText('uri', setupData.otpauthUri)}>
                {copiedField === 'uri' ? <Check size={14} /> : <Copy size={14} />}
                {copiedField === 'uri' ? '已复制' : '复制链接'}
              </button>
            </div>
          </SettingRow>
          <SettingRow hint="启用后不再显示。请先离线保存这些一次性恢复码，验证器丢失时可用来登录或解绑。" label="备用恢复码">
            <div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.4rem', marginBottom: '0.5rem' }}>
                {setupData.recoveryCodes.map((code) => (
                  <code key={code} style={{ padding: '0.2rem 0.45rem', borderRadius: '6px' }}>{code}</code>
                ))}
              </div>
              <button
                className="profile-secondary"
                onClick={() => copyText('recovery', setupData.recoveryCodes.join('\n'))}
                type="button"
              >
                {copiedField === 'recovery' ? <Check size={14} /> : <Copy size={14} />}
                {copiedField === 'recovery' ? '已复制全部恢复码' : '复制全部备用恢复码'}
              </button>
            </div>
          </SettingRow>
          <SettingRow htmlFor={ids.enableCode} hint="在验证器中添加后，输入显示的 6 位数字完成激活。" label="确认动态码">
            <input
              autoComplete="one-time-code"
              id={ids.enableCode}
              inputMode="numeric"
              maxLength={12}
              onChange={(event) => setEnableCode(event.target.value.replace(/\D/g, '').slice(0, 6))}
              placeholder="输入 6 位动态码"
              value={enableCode}
            />
          </SettingRow>
          <div className="profile-section-foot">
            <button className="profile-primary" disabled={busy || enableCode.length !== 6} type="submit">
              {busy ? '验证中...' : '确认启用两步验证'}
            </button>
            <button
              className="profile-secondary"
              disabled={busy}
              onClick={() => { setSetupData(null); setEnableCode(''); }}
              type="button"
            >
              取消
            </button>
          </div>
        </form>
      ) : null}

      {!loading && !status?.errorLoad && enabled ? (
        <div className="profile-2fa-enabled">
          <SettingRow
            hint={`剩余 ${mfaState?.recoveryRemaining ?? 0} 个一次性备用恢复码。`}
            label="当前状态"
          >
            <div className="profile-readonly">
              <em><ShieldCheck size={14} /> 已开启</em>
              <button
                className="profile-secondary"
                onClick={() => { setShowDisable((v) => !v); setStatus(null); }}
                type="button"
              >
                {showDisable ? '收起' : '关闭两步验证'}
              </button>
            </div>
          </SettingRow>

          {showDisable ? (
            <form onSubmit={handleDisable}>
              <SettingRow htmlFor={ids.disablePass} label="当前密码">
                <input
                  autoComplete="current-password"
                  id={ids.disablePass}
                  onChange={(event) => setDisablePassword(event.target.value)}
                  type="password"
                  value={disablePassword}
                />
              </SettingRow>
              <SettingRow htmlFor={ids.disableCode} hint="输入当前 6 位动态码或备用恢复码。" label="两步验证码">
                <input
                  autoComplete="one-time-code"
                  id={ids.disableCode}
                  maxLength={32}
                  onChange={(event) => setDisableCode(event.target.value)}
                  placeholder="6 位动态码或恢复码"
                  value={disableCode}
                />
              </SettingRow>
              <div className="profile-section-foot">
                <button
                  className="profile-secondary"
                  disabled={busy || !disablePassword || !disableCode.trim()}
                  type="submit"
                >
                  {busy ? '处理中...' : '确认关闭两步验证'}
                </button>
              </div>
            </form>
          ) : null}
        </div>
      ) : null}

      {status ? <StatusLine status={status} /> : null}
    </ProfileSection>
  );
}
