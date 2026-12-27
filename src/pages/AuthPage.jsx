import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Clapperboard,
  Eye,
  EyeOff,
  Image,
  Loader2,
  Lock,
  LogIn,
  Mail,
  Server,
  ShieldCheck,
  User,
  UserPlus,
  WandSparkles,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { codeSentMessage, readEmailChallenge, saveEmailChallenge } from '../utils/emailChallenge';
import { formatUserError } from '../utils/userErrors';
import { REGISTRATION_CLOSED_MESSAGE } from '../utils/appConstants';
import { getServerConfig, isNativeAndroid } from '../utils/nativeBridge';
import BrandLogo from '../components/BrandLogo';
import AuthBackground from '../components/AuthBackground';
import AuthStudioPreview from '../components/AuthStudioPreview';
import ServerConfigSheet from '../components/ServerConfigSheet';
import ThemeToggle from '../components/ThemeToggle';
import '../styles/studio-surfaces.css';
import '../styles/auth.css';

const AUTH_EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function AuthPage({ mode, onAuthSuccess, onSwitchMode, onShowHome }) {
  const isRegister = mode === 'register';
  const nativeAndroid = isNativeAndroid();
  const purpose = isRegister ? 'register' : 'reset';
  const [challenge, setChallenge] = useState(() => nativeAndroid ? null : readEmailChallenge(purpose));
  const [isReset, setIsReset] = useState(!isRegister && Boolean(challenge));
  const needsCode = isRegister || isReset;
  const [siteControl, setSiteControl] = useState(null);
  const [name, setName] = useState('');
  const [email, setEmail] = useState(challenge?.email || '');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [confirmPassword, setConfirmPassword] = useState('');
  const [mfaRequired, setMfaRequired] = useState(false);
  const [totpCode, setTotpCode] = useState('');
  const [verificationCode, setVerificationCode] = useState('');
  const verificationChallengeId = challenge?.challengeId;
  const codeInput = useRef(null);
  const [now, setNow] = useState(Date.now);
  const resendSeconds = Math.max(0, Math.ceil(((challenge?.retryAt || 0) - now) / 1000));
  const expired = Boolean(verificationChallengeId && challenge.expiresAt <= now);
  const [isSendingCode, setIsSendingCode] = useState(false);
  const [codeMessage, setCodeMessage] = useState(challenge ? '请用刚才收到的验证码继续验证。' : '');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [serverSheetOpen, setServerSheetOpen] = useState(false);
  const [serverRevision, setServerRevision] = useState(0);
  const [serverUrlLabel, setServerUrlLabel] = useState('https://dreamer3.com');
  const registrationEnabled = siteControl?.registrationEnabled !== false;
  const registrationMessage = siteControl?.registrationMessage || REGISTRATION_CLOSED_MESSAGE;

  useEffect(() => {
    if (!nativeAndroid) return;
    getServerConfig()
      .then((cfg) => {
        if (cfg?.serverUrl) setServerUrlLabel(cfg.serverUrl);
      })
      .catch(() => {});
  }, [nativeAndroid, serverRevision]);

  useEffect(() => {
    let isMounted = true;
    apiRequest('/submission-control')
      .then((control) => {
        if (isMounted) setSiteControl(control);
      })
      .catch(() => {
        // The backend remains authoritative if the public status request is unavailable.
      });
    return () => {
      isMounted = false;
    };
  }, [serverRevision]);

  useEffect(() => {
    if (!challenge) return undefined;
    let timer;
    function sync() {
      window.clearTimeout(timer);
      const time = Date.now();
      setNow(time);
      // Background tabs throttle timers. Recalculate from the server's durations.
      const untilRetry = challenge.retryAt - time;
      const untilExpiry = challenge.expiresAt - time;
      if (untilRetry > 0) timer = window.setTimeout(sync, Math.min(1000, untilRetry));
      else if (untilExpiry > 0) timer = window.setTimeout(sync, untilExpiry);
    }
    sync();
    document.addEventListener('visibilitychange', sync);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', sync);
    };
  }, [challenge]);

  function updateChallenge(next) {
    setNow(Date.now());
    setChallenge(next);
    if (!nativeAndroid) saveEmailChallenge(next);
  }

  function changeResetMode(next, message = '') {
    setIsReset(next);
    setPassword('');
    setShowPassword(false);
    setConfirmPassword('');
    setMfaRequired(false);
    setTotpCode('');
    updateChallenge(null);
    setVerificationCode('');
    setCodeMessage(message);
    setError('');
  }

  function handleEmailChange(event) {
    const nextEmail = event.target.value;
    setEmail(nextEmail);
    setMfaRequired(false);
    setTotpCode('');
    if (challenge && nextEmail.trim().toLowerCase() !== challenge.email) {
      setVerificationCode('');
      updateChallenge(null);
      setCodeMessage('');
      setError('邮箱已修改，请重新获取验证码。');
    }
  }

  async function handleSendVerificationCode() {
    if (isSendingCode || isSubmitting || resendSeconds > 0) return;
    const normalizedEmail = email.trim().toLowerCase();
    setError('');
    setCodeMessage('');
    if (isRegister && !registrationEnabled) {
      setError(registrationMessage);
      return;
    }
    if (!AUTH_EMAIL_PATTERN.test(normalizedEmail)) {
      setError('请输入有效的邮箱地址。');
      return;
    }

    setIsSendingCode(true);
    try {
      const result = await apiRequest(isReset ? '/auth/password-reset/code' : '/auth/register/code', {
        method: 'POST',
        body: JSON.stringify({ email: normalizedEmail }),
      });
      const sentAt = Date.now();
      const lifetime = Number(result.expiresIn) || 300;
      updateChallenge({
        purpose, email: normalizedEmail, challengeId: result.challengeId,
        expiresAt: sentAt + lifetime * 1000, retryAt: sentAt + (Number(result.retryAfter) || 60) * 1000,
      });
      setVerificationCode('');
      setCodeMessage(codeSentMessage(purpose, lifetime, result.message));
      codeInput.current?.focus();
    } catch (requestError) {
      if (requestError.retryAfterMs > 0) {
        updateChallenge({ ...challenge, email: normalizedEmail, retryAt: Date.now() + requestError.retryAfterMs });
      }
      setError(requestError.message);
    } finally {
      setIsSendingCode(false);
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (isSubmitting || isSendingCode) return;
    setError('');

    const normalizedName = name.trim();
    const normalizedEmail = email.trim().toLowerCase();

    if (isRegister && !registrationEnabled) {
      setError(registrationMessage);
      return;
    }
    if (isRegister && Array.from(normalizedName).length < 2) {
      setError('请输入至少 2 个字符的昵称。');
      return;
    }
    if (!AUTH_EMAIL_PATTERN.test(normalizedEmail)) {
      setError('请输入有效的邮箱地址。');
      return;
    }
    if (needsCode && Array.from(password).length < 8) {
      setError('密码至少需要 8 个字符。');
      return;
    }
    if (needsCode && !password.trim()) {
      setError('密码不能全为空格。');
      return;
    }
    if (needsCode && password !== confirmPassword) {
      setError('两次输入的密码不一致。');
      return;
    }
    if (
      needsCode
      && (!verificationChallengeId || challenge.email !== normalizedEmail || !/^\d{6}$/.test(verificationCode))
    ) {
      setError('请先获取并输入 6 位邮箱验证码。');
      codeInput.current?.focus();
      return;
    }
    if (needsCode && challenge.expiresAt <= Date.now()) {
      setError('验证码已过期，请重新获取。');
      codeInput.current?.focus();
      return;
    }

    setIsSubmitting(true);

    try {
      if (isReset) {
        await apiRequest('/auth/password-reset', {
          method: 'POST',
          body: JSON.stringify({
            email: normalizedEmail,
            newPassword: password,
            challengeId: verificationChallengeId,
            verificationCode,
          }),
        });
        changeResetMode(false, '密码已重置，请使用新密码登录。');
        return;
      }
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
      if (!nativeAndroid) saveEmailChallenge(null);
      onAuthSuccess(result, isRegister);
    } catch (requestError) {
      if (!needsCode && requestError?.mfaRequired === 'totp') {
        setMfaRequired(true);
      } else if (needsCode && requestError.status === 400 && requestError.message.includes('验证码')) {
        codeInput.current?.select();
      }
      setError(requestError.message);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className={`auth-shell auth-scene${needsCode ? ' auth-register' : ''}`}>
      <AuthBackground />
      <nav className="intro-nav auth-nav" aria-label="账号导航">
        {onShowHome ? (
          <button
            className="brand-mark brand-button"
            type="button"
            onClick={onShowHome}
            title="返回首页介绍"
          >
            <BrandLogo />
            <span className="studio-brand-copy"><strong>梦之镜</strong><small>AI VIDEO WORKSPACE</small></span>
          </button>
        ) : (
          <div className="brand-mark">
            <BrandLogo />
            <span className="studio-brand-copy"><strong>梦之镜</strong><small>AI VIDEO WORKSPACE</small></span>
          </div>
        )}
        <div className="auth-nav-actions">
          {nativeAndroid ? (
            <button
              className="auth-server-trigger"
              type="button"
              onClick={() => setServerSheetOpen(true)}
              aria-label="切换后端服务器"
              title={`当前服务器：${serverUrlLabel}`}
            >
              <Server size={15} />
              <span>服务器</span>
            </button>
          ) : null}
          <ThemeToggle />
          <button
            className="ghost-button"
            type="button"
            disabled={isSendingCode || isSubmitting || (!needsCode && !registrationEnabled)}
            onClick={isReset ? () => changeResetMode(false) : onSwitchMode}
          >
            {needsCode ? <LogIn size={16} /> : <UserPlus size={16} />}
            {isReset ? '返回登录' : isRegister ? '已有账号，去登录' : registrationEnabled ? '注册新账号' : '新用户注册已暂停'}
          </button>
        </div>
      </nav>

      <section className="auth-layout">
        <form className="auth-card" noValidate={needsCode} onSubmit={handleSubmit}>
          <div className="auth-card-head">
            <h2>{isReset ? '找回密码' : isRegister ? '开启你的创作之旅' : '欢迎回来'}{!needsCode && <span className="auth-welcome-dot">。</span>}</h2>
            <p>{isReset ? '用注册邮箱接收验证码，设置新密码。' : isRegister ? '创建账号，拥有自己的 AI 创作空间' : '登录梦之镜，继续创作'}</p>
          </div>

          {isRegister && !registrationEnabled ? (
            <div className="api-error" role="alert" aria-live="polite">
              <AlertTriangle size={15} />
              <span>{registrationMessage}</span>
            </div>
          ) : null}

          {isRegister ? (
            <label className="auth-field">
              <span>姓名 / 昵称</span>
              <div>
                <User size={17} />
                <input
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="例如：Bruce"
                  autoComplete="name"
                  minLength={2}
                  maxLength={80}
                  required
                />
              </div>
            </label>
          ) : null}

          <label className="auth-field">
            <span>邮箱</span>
            <div>
              <Mail size={17} />
              <input
                type="email"
                value={email}
                onChange={handleEmailChange}
                readOnly={isSendingCode || isSubmitting}
                placeholder="you@example.com"
                autoComplete="email"
                autoCapitalize="none"
                autoCorrect="off"
                maxLength={254}
                required
              />
            </div>
          </label>

          {needsCode ? (
            <div className="auth-field auth-verification-field">
              <span>邮箱验证码</span>
              <div className="auth-verification-row">
                <ShieldCheck size={17} />
                <input
                  ref={codeInput}
                  aria-label="邮箱验证码"
                  aria-describedby="auth-code-hint"
                  value={verificationCode}
                  onChange={(event) => setVerificationCode(event.target.value.replace(/\D/g, '').slice(0, 6))}
                  onPaste={(event) => {
                    const digits = event.clipboardData.getData('text').replace(/\D/g, '');
                    if (digits.length === 6) {
                      event.preventDefault();
                      setVerificationCode(digits);
                    }
                  }}
                  placeholder="输入 6 位验证码"
                  autoComplete="one-time-code"
                  inputMode="numeric"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  required
                />
                <button
                  className="verification-code-button"
                  type="button"
                  aria-label={isSendingCode ? '正在发送验证码' : undefined}
                  onClick={handleSendVerificationCode}
                  disabled={
                    isSendingCode
                    || isSubmitting
                    || (isRegister && !registrationEnabled)
                    || resendSeconds > 0
                    || !AUTH_EMAIL_PATTERN.test(email.trim().toLowerCase())
                  }
                >
                  {isSendingCode
                    ? <Loader2 className="spin" size={15} />
                    : resendSeconds > 0
                      ? `${resendSeconds}s`
                      : verificationChallengeId
                        ? '重新发送'
                        : '获取验证码'}
                </button>
              </div>
              <p className={`auth-field-hint${expired ? ' is-expired' : codeMessage ? ' is-sent' : ''}`}
                id="auth-code-hint" role={codeMessage || expired ? 'status' : undefined}>
                {expired ? '验证码已过期，请重新获取。' : codeMessage || '未收到验证码？请检查垃圾邮件或拦截文件夹。'}
              </p>
            </div>
          ) : null}

          <div className="auth-field">
            <span className="auth-password-heading">
              <label htmlFor="auth-password">{isReset ? '新密码' : '密码'}</label>
              {!needsCode && (
                <button
                  type="button"
                  className="auth-forgot"
                  disabled={isSubmitting}
                  onClick={() => changeResetMode(true)}
                >
                  忘记密码？
                </button>
              )}
            </span>
            <div>
              <Lock size={17} />
              <input
                id="auth-password"
                key={needsCode ? 'new' : 'current'}
                type={showPassword ? 'text' : 'password'}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder={needsCode ? '设置至少 8 位密码' : '请输入密码'}
                autoComplete={needsCode ? 'new-password' : 'current-password'}
                aria-describedby={needsCode ? 'register-password-hint' : undefined}
                minLength={needsCode ? 8 : undefined}
                maxLength={128}
                required
              />
              <button
                className="auth-password-toggle"
                type="button"
                aria-label={showPassword ? '隐藏密码' : '显示密码'}
                aria-pressed={showPassword}
                onClick={() => setShowPassword((visible) => !visible)}
              >
                {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
              </button>
            </div>
          </div>

          {needsCode ? (
            <p className="auth-field-hint" id="register-password-hint">至少 8 个字符</p>
          ) : null}

          {needsCode ? (
            <label className="auth-field">
              <span>确认密码</span>
              <div>
                <Lock size={17} />
                <input
                  type="password"
                  value={confirmPassword}
                  onChange={(event) => setConfirmPassword(event.target.value)}
                  placeholder="再次输入密码"
                  autoComplete="new-password"
                  minLength={8}
                  maxLength={128}
                  required
                />
              </div>
            </label>
          ) : null}

          {!needsCode && mfaRequired ? (
            <label className="auth-field">
              <span>两步验证码 / 备用恢复码</span>
              <div>
                <ShieldCheck size={17} />
                <input
                  type="text"
                  inputMode="text"
                  autoFocus
                  autoComplete="one-time-code"
                  value={totpCode}
                  onChange={(event) => setTotpCode(event.target.value)}
                  placeholder="输入验证器 6 位动态码或 8 位恢复码"
                  maxLength={32}
                  required
                />
              </div>
            </label>
          ) : null}

          {!needsCode && codeMessage ? (
            <div className="api-success auth-code-message" role="status" aria-live="polite">
              <Check size={15} />
              <span>{codeMessage}</span>
            </div>
          ) : null}

          {error ? (
            <div className="api-error is-refusal" key={error} role="alert" aria-live="polite">
              <AlertTriangle size={15} />
              <span>{formatUserError(error)}</span>
            </div>
          ) : null}

          <button
            className="submit-button"
            type="submit"
            disabled={isSubmitting || isSendingCode || (isRegister && !registrationEnabled) || (!needsCode && (!email.trim() || !password))}
          >
            {isSubmitting ? <Loader2 className="spin" size={18} /> : null}
            {isSubmitting ? '处理中...' : isReset ? '重置密码' : isRegister ? '注册并进入创作台' : '登录并开始创作'}
            {!isSubmitting ? <ArrowRight size={17} /> : null}
          </button>

          <button
            className="auth-switch"
            disabled={isSendingCode || isSubmitting || (!needsCode && !registrationEnabled)}
            type="button"
            onClick={isReset ? () => changeResetMode(false) : onSwitchMode}
          >
            {isReset ? '返回登录' : isRegister ? '已有账号？立即登录' : registrationEnabled ? '还没有账号？现在注册' : '新用户注册暂时关闭'}
          </button>
        </form>

        <div className="auth-copy">
          {isRegister ? (
            <h1>让灵感，<br /><span>从此刻开始。</span></h1>
          ) : (
            <h1 className="auth-film-title">把想象，<br />拍成电影<span>。</span></h1>
          )}
          <p>从一句描述，到一段精彩。用 AI 生成图像与视频，和 AI 导演一起，把脑海中的画面变成作品。</p>
          <AuthStudioPreview />
          <div className="auth-capabilities">
            <span><Clapperboard size={15} />视频创作</span>
            <span><Image size={15} />图像生成</span>
            <span><WandSparkles size={15} />AI 导演</span>
          </div>
        </div>
      </section>
      <footer className="auth-footer">
        <span>梦之镜</span>
        {nativeAndroid ? (
          <button
            type="button"
            className="auth-server-trigger"
            onClick={() => setServerSheetOpen(true)}
          >
            <Server size={13} />
            {serverUrlLabel}
          </button>
        ) : null}
      </footer>
      {nativeAndroid ? (
        <ServerConfigSheet
          open={serverSheetOpen}
          onClose={() => setServerSheetOpen(false)}
          onSaved={(next) => {
            changeResetMode(false);
            setEmail('');
            if (next?.serverUrl) setServerUrlLabel(next.serverUrl);
            setError('');
            setServerRevision((count) => count + 1);
          }}
        />
      ) : null}
    </main>
  );
}


export default AuthPage;
