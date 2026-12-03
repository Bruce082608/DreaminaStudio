import { useEffect, useState } from 'react';
import {
  ArrowRight,
  Bot,
  Clapperboard,
  Cloud,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  Mail,
  Server,
  ShieldCheck,
  User,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { formatUserError } from '../utils/userErrors';
import { REGISTRATION_CLOSED_MESSAGE } from '../utils/appConstants';
import { getServerConfig } from '../utils/nativeBridge';
import DesktopSettings from '../components/desktop/DesktopSettings';
import DesktopTitlebar from '../components/desktop/DesktopTitlebar';
import ServerConfigSheet from '../components/ServerConfigSheet';
import { motionReduced } from '../utils/motionPreference';
import wallpaperVideo from '../assets/auth-wallpaper.mp4';
import wallpaperPoster from '../assets/auth-wallpaper-poster.webp';
import '../styles/desktop-studio.css';

const AUTH_EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function DesktopAuthPage({ mode = 'login', onAuthSuccess, onSwitchMode }) {
  const isRegister = mode === 'register';
  const [siteControl, setSiteControl] = useState(null);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [mfaRequired, setMfaRequired] = useState(false);
  const [totpCode, setTotpCode] = useState('');
  const [verificationCode, setVerificationCode] = useState('');
  const [verificationChallengeId, setVerificationChallengeId] = useState('');
  const [verificationEmail, setVerificationEmail] = useState('');
  const [resendSeconds, setResendSeconds] = useState(0);
  const [isSendingCode, setIsSendingCode] = useState(false);
  const [codeMessage, setCodeMessage] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [serverSheetOpen, setServerSheetOpen] = useState(false);
  const [serverRevision, setServerRevision] = useState(0);
  const [serverUrlLabel, setServerUrlLabel] = useState('dreaminastudio.xyz');
  const [serviceState, setServiceState] = useState('pending');
  // The moving wallpaper waits a moment so the form is ready first.
  const [wallpaperEnabled, setWallpaperEnabled] = useState(false);
  useEffect(() => {
    if (motionReduced()) return undefined;
    const timer = window.setTimeout(() => setWallpaperEnabled(true), 900);
    return () => window.clearTimeout(timer);
  }, []);

  const registrationEnabled = siteControl?.registrationEnabled !== false;
  const registrationMessage = siteControl?.registrationMessage || REGISTRATION_CLOSED_MESSAGE;

  useEffect(() => {
    getServerConfig()
      .then((cfg) => {
        if (cfg?.serverUrl) {
          setServerUrlLabel(cfg.serverUrl.replace(/^https?:\/\//i, ''));
        }
      })
      .catch(() => {});
  }, [serverRevision]);

  useEffect(() => {
    let mounted = true;
    apiRequest('/submission-control', {
      requestPolicy: { requestLabel: '连接服务', timeoutMs: 8000, maxRetries: 0 },
    })
      .then((control) => {
        if (!mounted) return;
        setSiteControl(control);
        setServiceState('online');
      })
      .catch(() => {
        if (mounted) setServiceState('offline');
      });
    return () => {
      mounted = false;
    };
  }, [serverRevision]);

  useEffect(() => {
    if (resendSeconds <= 0) return undefined;
    const timer = window.setTimeout(() => {
      setResendSeconds((current) => Math.max(0, current - 1));
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [resendSeconds]);

  function handleEmailChange(event) {
    const nextEmail = event.target.value;
    setEmail(nextEmail);
    setMfaRequired(false);
    setTotpCode('');
    if (verificationEmail && nextEmail.trim().toLowerCase() !== verificationEmail) {
      setVerificationCode('');
      setVerificationChallengeId('');
      setVerificationEmail('');
      setResendSeconds(0);
      setCodeMessage('');
      setError('邮箱已修改，请重新获取验证码。');
    }
  }

  async function handleSendVerificationCode() {
    const normalizedEmail = email.trim().toLowerCase();
    setError('');
    setCodeMessage('');
    if (!registrationEnabled) {
      setError(registrationMessage);
      return;
    }
    if (!AUTH_EMAIL_PATTERN.test(normalizedEmail)) {
      setError('请输入有效的邮箱地址。');
      return;
    }
    setIsSendingCode(true);
    try {
      const result = await apiRequest('/auth/register/code', {
        method: 'POST',
        body: JSON.stringify({ email: normalizedEmail }),
      });
      setVerificationChallengeId(result.challengeId);
      setVerificationEmail(normalizedEmail);
      setVerificationCode('');
      setResendSeconds(Number(result.retryAfter) || 60);
      setCodeMessage('验证码已发送，请在 5 分钟内完成验证。');
    } catch (requestError) {
      setError(formatUserError(requestError.message));
    } finally {
      setIsSendingCode(false);
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setError('');

    const normalizedName = name.trim();
    const normalizedEmail = email.trim().toLowerCase();

    if (isRegister && !registrationEnabled) {
      setError(registrationMessage);
      return;
    }
    if (isRegister && normalizedName.length < 2) {
      setError('请输入至少 2 个字符的昵称。');
      return;
    }
    if (!AUTH_EMAIL_PATTERN.test(normalizedEmail)) {
      setError('请输入有效的邮箱地址。');
      return;
    }
    if (isRegister && Array.from(password).length < 8) {
      setError('密码至少需要 8 个字符。');
      return;
    }
    if (isRegister && password !== confirmPassword) {
      setError('两次输入的密码不一致。');
      return;
    }
    if (
      isRegister
      && (!verificationChallengeId || verificationEmail !== normalizedEmail || !/^\d{6}$/.test(verificationCode))
    ) {
      setError('请先获取并输入 6 位邮箱验证码。');
      return;
    }

    setIsSubmitting(true);
    try {
      const payload = isRegister
        ? {
          name: normalizedName,
          email: normalizedEmail,
          password,
          challengeId: verificationChallengeId,
          verificationCode,
        }
        : {
          email: normalizedEmail,
          password,
          ...(mfaRequired || totpCode.trim() ? { totpCode: totpCode.trim() } : {}),
        };
      const result = await apiRequest(isRegister ? '/auth/register' : '/auth/login', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      onAuthSuccess(result, isRegister);
    } catch (requestError) {
      if (requestError?.mfaRequired) {
        setMfaRequired(true);
      }
      setError(formatUserError(requestError.message));
    } finally {
      setIsSubmitting(false);
    }
  }

  const serviceLabel = serviceState === 'online'
    ? '服务已连接'
    : serviceState === 'pending'
      ? '正在连接服务…'
      : '服务未连接，点击切换服务器';

  return (
    <div className="dt-shell dt-auth">
      <DesktopTitlebar
        crumb={isRegister ? '注册账号' : '登录'}
        settings={<DesktopSettings serviceState={serviceState} serviceStateLabel={serviceLabel} onOpenServerConfig={() => setServerSheetOpen(true)} />}
      />

      <main className="dt-auth-stage">
        <section className="dt-auth-art" aria-hidden="true">
          {wallpaperEnabled ? (
            <video autoPlay muted loop playsInline preload="none" poster={wallpaperPoster} tabIndex={-1}>
              <source src={wallpaperVideo} type="video/mp4" />
            </video>
          ) : null}
          <div className="dt-auth-art-brand">
            <img src="/dreamina-logo-192.png" alt="" width="30" height="30" draggable="false" />
            <span>Dreamina Studio</span>
          </div>
          <div className="dt-auth-art-copy">
            <h2>一句话描述，<br />生成你的下一个镜头</h2>
            <p>视频、图片与 AI 导演分镜都在这里完成，作品和积分与网页端、手机端实时同步。</p>
            <ul className="dt-auth-art-points">
              <li style={{ '--i': 0 }}><Clapperboard size={13} />文生视频 · 图生视频</li>
              <li style={{ '--i': 1 }}><Bot size={13} />AI 导演分镜</li>
              <li style={{ '--i': 2 }}><Cloud size={13} />多端云同步</li>
            </ul>
          </div>
        </section>

        <section className="dt-auth-panel">
          <div className="dt-auth-card">
            <header className="dt-auth-head">
              <h1>{isRegister ? '创建创作账号' : '欢迎回来'}</h1>
              <p>{isRegister ? '注册后即可在桌面端开始创作' : '登录 Dreamina Studio 继续创作'}</p>
            </header>

            {isRegister && !registrationEnabled ? (
              <p className="dt-auth-alert" role="status">{registrationMessage}</p>
            ) : null}

            <form className="dt-auth-form" onSubmit={handleSubmit}>
              {isRegister ? (
                <label className="dt-auth-field">
                  <span>昵称</span>
                  <div className="dt-auth-input-box">
                    <User size={15} aria-hidden="true" />
                    <input
                      type="text"
                      value={name}
                      onChange={(event) => setName(event.target.value)}
                      placeholder="输入你的创作者名称"
                      autoComplete="nickname"
                      required
                    />
                  </div>
                </label>
              ) : null}

              <label className="dt-auth-field">
                <span>邮箱</span>
                <div className="dt-auth-input-box">
                  <Mail size={15} aria-hidden="true" />
                  <input
                    type="email"
                    value={email}
                    onChange={handleEmailChange}
                    placeholder="name@example.com"
                    autoComplete="email"
                    autoFocus
                    required
                  />
                </div>
              </label>

              {isRegister ? (
                <label className="dt-auth-field">
                  <span>邮箱验证码</span>
                  <div className="dt-auth-code-row">
                    <div className="dt-auth-input-box">
                      <ShieldCheck size={15} aria-hidden="true" />
                      <input
                        type="text"
                        inputMode="numeric"
                        maxLength={6}
                        value={verificationCode}
                        onChange={(event) => setVerificationCode(event.target.value.replace(/\D/g, '').slice(0, 6))}
                        placeholder="6 位数字验证码"
                        required
                      />
                    </div>
                    <button
                      type="button"
                      className="dt-auth-code-btn"
                      disabled={isSendingCode || resendSeconds > 0 || !email.trim()}
                      onClick={() => void handleSendVerificationCode()}
                    >
                      {isSendingCode ? '发送中…' : resendSeconds > 0 ? `${resendSeconds} 秒后重发` : '获取验证码'}
                    </button>
                  </div>
                </label>
              ) : null}

              <label className="dt-auth-field">
                <span>密码</span>
                <div className="dt-auth-input-box">
                  <Lock size={15} aria-hidden="true" />
                  <input
                    type={showPassword ? 'text' : 'password'}
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    placeholder={isRegister ? '至少 8 个字符' : '输入账号密码'}
                    autoComplete={isRegister ? 'new-password' : 'current-password'}
                    required
                  />
                  <button
                    type="button"
                    className="dt-auth-eye"
                    aria-label={showPassword ? '隐藏密码' : '显示密码'}
                    title={showPassword ? '隐藏密码' : '显示密码'}
                    onClick={() => setShowPassword((value) => !value)}
                  >
                    {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
                  </button>
                </div>
              </label>

              {isRegister ? (
                <label className="dt-auth-field">
                  <span>确认密码</span>
                  <div className="dt-auth-input-box">
                    <Lock size={15} aria-hidden="true" />
                    <input
                      type={showPassword ? 'text' : 'password'}
                      value={confirmPassword}
                      onChange={(event) => setConfirmPassword(event.target.value)}
                      placeholder="再次输入密码"
                      autoComplete="new-password"
                      required
                    />
                  </div>
                </label>
              ) : null}

              {!isRegister && mfaRequired ? (
                <label className="dt-auth-field">
                  <span>两步验证码</span>
                  <div className="dt-auth-input-box">
                    <ShieldCheck size={15} aria-hidden="true" />
                    <input
                      type="text"
                      inputMode="numeric"
                      maxLength={8}
                      value={totpCode}
                      onChange={(event) => setTotpCode(event.target.value)}
                      placeholder="身份验证器中的 6 位动态口令"
                      autoFocus
                      required
                    />
                  </div>
                </label>
              ) : null}

              {codeMessage ? <p className="dt-auth-info" role="status">{codeMessage}</p> : null}
              {error ? <p className="dt-auth-alert" role="alert">{error}</p> : null}

              <button type="submit" className="dt-auth-submit" disabled={isSubmitting}>
                {isSubmitting ? <Loader2 size={16} className="dt-spin" /> : null}
                <span>{isSubmitting ? '正在处理…' : isRegister ? '注册并进入工作台' : '登录'}</span>
                {!isSubmitting ? <ArrowRight size={15} /> : null}
              </button>
            </form>

            <p className="dt-auth-switch">
              {isRegister ? '已有账号？' : '还没有账号？'}
              <button type="button" onClick={onSwitchMode}>{isRegister ? '直接登录' : '注册新账号'}</button>
            </p>
          </div>

          <footer className="dt-auth-foot">
            <span className="dt-auth-server" title={`${serviceLabel}（${serverUrlLabel}）`}>
              <i className={`is-${serviceState}`} aria-hidden="true" />
              <Server size={12} aria-hidden="true" />
              <span>{serverUrlLabel}</span>
            </span>
          </footer>
        </section>
      </main>

      <ServerConfigSheet
        open={serverSheetOpen}
        onClose={() => setServerSheetOpen(false)}
        onSaved={() => setServerRevision((value) => value + 1)}
      />
    </div>
  );
}
