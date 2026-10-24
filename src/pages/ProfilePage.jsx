import { useEffect, useRef, useState } from 'react';
import {
  ArrowLeft,
  BadgeCheck,
  Camera,
  Coins,
  Loader2,
  LogOut,
  Save,
  Shield,
  UserRound,
} from 'lucide-react';
import BrandLogo from '../components/BrandLogo';
import { apiRequest } from '../utils/api';
import { formatUserError } from '../utils/userErrors';
import { formatDate, formatNumber } from '../utils/formatters';
import '../styles/profile.css';

const AVATAR_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);
const MAX_AVATAR_BYTES = 5 * 1024 * 1024;

export default function ProfilePage({
  auth,
  onAuthUpdated,
  onLogout,
  onShowAdmin,
  onShowCreate,
  onShowCredits,
}) {
  const fileInputRef = useRef(null);
  const previewUrlRef = useRef('');
  const [name, setName] = useState(auth?.user?.name || '');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [avatarPreview, setAvatarPreview] = useState(auth?.user?.avatarUrl || '');
  const [savingProfile, setSavingProfile] = useState(false);
  const [uploadingAvatar, setUploadingAvatar] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => () => {
    if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
  }, []);

  async function handleAvatarChange(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    if (!AVATAR_TYPES.has(file.type)) {
      setError('头像仅支持 JPG、PNG 或 WebP 图片。');
      return;
    }
    if (file.size > MAX_AVATAR_BYTES) {
      setError('头像不能超过 5 MB。');
      return;
    }

    if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
    previewUrlRef.current = URL.createObjectURL(file);
    setAvatarPreview(previewUrlRef.current);
    setUploadingAvatar(true);
    setMessage('');
    setError('');
    try {
      const body = new FormData();
      body.append('avatar', file, file.name);
      const nextAuth = await apiRequest('/auth/me/avatar', {
        method: 'POST',
        authToken: auth?.token,
        body,
      });
      onAuthUpdated(nextAuth);
      setAvatarPreview(nextAuth.user.avatarUrl || previewUrlRef.current);
      setMessage('头像已更新。');
    } catch (requestError) {
      setAvatarPreview(auth?.user?.avatarUrl || '');
      setError(requestError.message);
    } finally {
      setUploadingAvatar(false);
    }
  }

  async function handleProfileSubmit(event) {
    event.preventDefault();
    if (name.trim().length < 2) {
      setError('昵称至少需要 2 个字符。');
      return;
    }
    if (newPassword && newPassword.length < 8) {
      setError('新密码至少需要 8 个字符。');
      return;
    }
    setSavingProfile(true);
    setMessage('');
    setError('');
    try {
      const nextAuth = await apiRequest('/auth/me', {
        method: 'PATCH',
        authToken: auth?.token,
        body: JSON.stringify({
          name: name.trim(),
          currentPassword: currentPassword || undefined,
          newPassword: newPassword || undefined,
        }),
      });
      onAuthUpdated(nextAuth);
      setCurrentPassword('');
      setNewPassword('');
      setMessage('个人信息已保存。');
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSavingProfile(false);
    }
  }

  const displayName = auth?.user?.name || '账户';
  const initial = Array.from(displayName)[0] || 'D';

  return (
    <div className="profile-page">
      <header className="profile-header">
        <button className="profile-brand" onClick={onShowCreate} type="button">
          <BrandLogo />
          <span><strong>Dreamina Studio</strong><small>PERSONAL CENTER</small></span>
        </button>
        <nav aria-label="个人中心导航">
          <button onClick={onShowCreate} type="button"><ArrowLeft size={16} />创作台</button>
          <button onClick={onShowCredits} type="button"><Coins size={16} />积分中心</button>
          {auth?.user?.role === 'admin' ? (
            <button onClick={onShowAdmin} type="button"><Shield size={16} />管理后台</button>
          ) : null}
          <button className="danger" onClick={onLogout} type="button"><LogOut size={16} />退出</button>
        </nav>
      </header>

      <main className="profile-main">
        <section className="profile-intro">
          <span><UserRound size={15} />个人中心</span>
          <h1>账户资料</h1>
          <p>管理你的头像、昵称与登录密码。</p>
        </section>

        <div className="profile-layout">
          <aside className="profile-summary">
            <div className="profile-avatar-wrap">
              <span className="profile-avatar">
                {avatarPreview ? <img alt="用户头像" src={avatarPreview} /> : initial}
                {uploadingAvatar ? <i><Loader2 className="spin" size={22} /></i> : null}
              </span>
              <button
                aria-label="上传头像"
                disabled={uploadingAvatar}
                onClick={() => fileInputRef.current?.click()}
                title="上传头像"
                type="button"
              >
                <Camera size={17} />
              </button>
              <input
                accept="image/jpeg,image/png,image/webp"
                hidden
                onChange={handleAvatarChange}
                ref={fileInputRef}
                type="file"
              />
            </div>
            <strong>{displayName}</strong>
            <span>{auth?.user?.email}</span>
            <dl>
              <div><dt>账户角色</dt><dd>{auth?.user?.role === 'admin' ? '管理员' : '创作者'}</dd></div>
              <div><dt>积分余额</dt><dd>{formatNumber(auth?.user?.creditBalance ?? 0, '0')}</dd></div>
              <div><dt>注册时间</dt><dd>{formatDate(auth?.user?.createdAt)}</dd></div>
            </dl>
          </aside>

          <section className="profile-editor">
            <div className="profile-section-heading">
              <div><span>基础信息</span><strong>编辑账户资料</strong></div>
              <BadgeCheck size={20} />
            </div>
            <form onSubmit={handleProfileSubmit}>
              <div className="profile-form-grid">
                <label>
                  <span>昵称</span>
                  <input maxLength={80} onChange={(event) => setName(event.target.value)} value={name} />
                </label>
                <label>
                  <span>登录邮箱</span>
                  <input disabled value={auth?.user?.email || ''} />
                </label>
              </div>
              <div className="profile-password-section">
                <div><span>登录安全</span><strong>修改密码</strong></div>
                <div className="profile-form-grid">
                  <label>
                    <span>当前密码</span>
                    <input autoComplete="current-password" onChange={(event) => setCurrentPassword(event.target.value)} type="password" value={currentPassword} />
                  </label>
                  <label>
                    <span>新密码</span>
                    <input autoComplete="new-password" minLength={8} onChange={(event) => setNewPassword(event.target.value)} type="password" value={newPassword} />
                  </label>
                </div>
              </div>
              {error ? <div className="profile-message error" role="alert">{formatUserError(error)}</div> : null}
              {message ? <div className="profile-message success" role="status">{message}</div> : null}
              <div className="profile-form-actions">
                <button disabled={savingProfile} type="submit">
                  {savingProfile ? <Loader2 className="spin" size={17} /> : <Save size={17} />}
                  {savingProfile ? '保存中' : '保存修改'}
                </button>
              </div>
            </form>
          </section>
        </div>
      </main>
    </div>
  );
}
