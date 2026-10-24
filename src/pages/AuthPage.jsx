import { useEffect, useState } from 'react';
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
  ShieldCheck,
  User,
  UserPlus,
  WandSparkles,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { formatUserError } from '../utils/userErrors';
import { REGISTRATION_CLOSED_MESSAGE } from '../utils/appConstants';
import BrandLogo from '../components/BrandLogo';
import authWallpaper from '../assets/auth-wallpaper.mp4';
import authWallpaperPoster from '../assets/auth-wallpaper-poster.webp';
import '../styles/studio-surfaces.css';
import '../styles/auth.css';

const AUTH_EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function AuthPage({ mode, onAuthSuccess, onSwitchMode, onShowHome }) {
  const isRegister = mode === 'register';
  const [siteControl, setSiteControl] = useState(null);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [confirmPassword, setConfirmPassword] = useState('');
  const [verificationCode, setVerificationCode] = useState('');
  const [verificationChallengeId, setVerificationChallengeId] = useState('');
  const [verificationEmail, setVerificationEmail] = useState('');
  const [resendSeconds, setResendSeconds] = useState(0);
  const [isSendingCode, setIsSendingCode] = useState(false);
  const [codeMessage, setCodeMessage] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState('');
  const registrationEnabled = siteControl?.registrationEnabled !== false;
  const registrationMessage = siteControl?.registrationMessage || REGISTRATION_CLOSED_MESSAGE;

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
  }, []);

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
      setCodeMessage('验证码已发送，请在 5 分钟内完成验证；若未收到，请检查垃圾邮件或邮箱拦截文件夹。');
    } catch (requestError) {
      setError(requestError.message);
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
    if (isRegister && password.length < 8) {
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
        : { email: normalizedEmail, password };
      const result = await apiRequest(isRegister ? '/auth/register' : '/auth/login', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      onAuthSuccess(result);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className={`auth-shell${isRegister ? ' auth-register' : ''}`}>
      <video
        className="auth-wallpaper-video"
        autoPlay
        muted
        loop
        playsInline
        preload="auto"
        poster={authWallpaperPoster}
        aria-hidden="true"
        tabIndex={-1}
      >
        <source src={authWallpaper} type="video/mp4" />
      </video>
      <nav className="intro-nav auth-nav" aria-label="账号导航">
        <button className="brand-mark brand-button" type="button" onClick={onShowHome} aria-label="Dreamina Studio 首页">
          <BrandLogo />
          <span className="studio-brand-copy"><strong>Dreamina Studio</strong><small>AI VIDEO WORKSPACE</small></span>
        </button>
        <button
          className="ghost-button"
          type="button"
          disabled={!isRegister && !registrationEnabled}
          onClick={onSwitchMode}
        >
          {isRegister ? <LogIn size={16} /> : <UserPlus size={16} />}
          {isRegister ? '已有账号，去登录' : registrationEnabled ? '注册新账号' : '新用户注册已暂停'}
        </button>
      </nav>

      <section className="auth-layout">
        <div className="auth-copy">
          <h1>让灵感，<br /><span>{isRegister ? '从此刻开始。' : '继续发生。'}</span></h1>
          <p>
            从一句描述，到一段精彩。用 AI 生成图像与视频，
            和 AI 导演一起，把脑海中的画面变成作品。
          </p>
          <div className="auth-studio-preview" aria-hidden="true">
            <div className="auth-preview-tabs"><span className="selected">文生视频</span><span>图生视频</span><span>文生图</span><span>AI 导演</span></div>
            <div className="auth-preview-composer">
              <WandSparkles size={19} />
              <p>一个想法，就能开启新的故事。</p>
              <div><span>Seedance 2.0</span><span>16:9</span><span>720p</span><i><ArrowRight size={17} /></i></div>
            </div>
            <div className="auth-preview-caption"><span /><span /><span /><small>你的下一部作品，从这里开始</small></div>
          </div>
          <div className="auth-capabilities">
            <span><Clapperboard size={15} />视频创作</span>
            <span><Image size={15} />图像生成</span>
            <span><WandSparkles size={15} />AI 导演</span>
          </div>
        </div>

        <form className="auth-card" onSubmit={handleSubmit}>
          <div className="auth-card-head">
            <span>{isRegister ? <UserPlus size={20} /> : <LogIn size={20} />}</span>
            <div>
              <h2>{isRegister ? '开启你的创作之旅' : '欢迎回来'}{!isRegister ? <span className="auth-welcome-dot">。</span> : null}</h2>
              <p>{isRegister ? '创建账号，拥有自己的 AI 创作空间' : '登录 Dreamina Studio，继续你的创作'}</p>
            </div>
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
                placeholder="you@example.com"
                autoComplete="email"
                maxLength={254}
                required
              />
            </div>
          </label>

          {isRegister ? (
            <div className="auth-field auth-verification-field">
              <span>邮箱验证码</span>
              <div className="auth-verification-row">
                <ShieldCheck size={17} />
                <input
                  value={verificationCode}
                  onChange={(event) => setVerificationCode(event.target.value.replace(/\D/g, '').slice(0, 6))}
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
                  onClick={handleSendVerificationCode}
                  disabled={
                    isSendingCode
                    || !registrationEnabled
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
              <p className="auth-verification-hint">
                未收到验证码？请检查垃圾邮件、广告邮件或邮箱拦截文件夹。
              </p>
            </div>
          ) : null}

          <label className="auth-field">
            <span>密码</span>
            <div>
              <Lock size={17} />
              <input
                type={showPassword ? 'text' : 'password'}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder={isRegister ? '设置至少 8 位密码' : '请输入密码'}
                autoComplete={isRegister ? 'new-password' : 'current-password'}
                minLength={isRegister ? 8 : undefined}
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
          </label>

          {isRegister ? (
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

          {codeMessage ? (
            <div className="api-success auth-code-message" role="status" aria-live="polite">
              <Check size={15} />
              <span>{codeMessage}</span>
            </div>
          ) : null}

          {error ? (
            <div className="api-error" role="alert" aria-live="polite">
              <AlertTriangle size={15} />
              <span>{formatUserError(error)}</span>
            </div>
          ) : null}

          <button
            className="submit-button"
            disabled={
              isSubmitting
              || (isRegister && !registrationEnabled)
              || !email.trim()
              || !password.trim()
              || (
                isRegister
                && (
                  name.trim().length < 2
                  || password.length < 8
                  || password !== confirmPassword
                  || verificationEmail !== email.trim().toLowerCase()
                  || !verificationChallengeId
                  || !/^\d{6}$/.test(verificationCode)
                )
              )
            }
          >
            {isSubmitting ? <Loader2 className="spin" size={18} /> : null}
            {isSubmitting ? '处理中...' : isRegister ? '注册并进入创作台' : '登录并开始创作'}
            {!isSubmitting ? <ArrowRight size={17} /> : null}
          </button>

          <button
            className="auth-switch"
            disabled={!isRegister && !registrationEnabled}
            type="button"
            onClick={onSwitchMode}
          >
            {isRegister ? '已有账号？立即登录' : registrationEnabled ? '还没有账号？现在注册' : '新用户注册暂时关闭'}
          </button>
          <p className="auth-security-note"><ShieldCheck size={14} />Dreamina Studio</p>
        </form>
      </section>
      <footer className="auth-footer"><span>Dreamina Studio</span></footer>
    </main>
  );
}


export default AuthPage;
