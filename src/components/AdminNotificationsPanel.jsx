import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Loader2,
  Megaphone,
  PanelTop,
  Search,
  Send,
  UserRound,
  UsersRound,
} from 'lucide-react';
import { bannerActionHref, BANNER_MESSAGE_LIMIT } from '../utils/notificationFormat';
import AdminSentBanners from './AdminSentBanners';
import { NotificationBanner } from './SiteNotificationBanner';
import '../styles/admin-notifications.css';

const DEFAULT_TITLE = '梦之镜通知';
const DEFAULT_BANNER_COLOR = '#303b86';
const AUDIENCES = [
  { value: 'user', label: '指定用户', icon: UserRound },
  { value: 'all', label: '全站用户', icon: UsersRound },
];
const PRESENTATIONS = [
  { value: 'message', label: '站内通知', icon: Megaphone },
  { value: 'banner', label: '顶部横幅', icon: PanelTop },
];

export default function AdminNotificationsPanel({
  authToken,
  bannerListRevision,
  error,
  isSending,
  message: successMessage,
  onSend,
  users,
}) {
  const [audience, setAudience] = useState('user');
  const [presentation, setPresentation] = useState('message');
  const [recipientUserId, setRecipientUserId] = useState('');
  const [userQuery, setUserQuery] = useState('');
  const [title, setTitle] = useState(DEFAULT_TITLE);
  const [message, setMessage] = useState('');
  const [actionLabel, setActionLabel] = useState('');
  const [actionPath, setActionPath] = useState('');
  const [bannerColor, setBannerColor] = useState('');
  const [confirmedCount, setConfirmedCount] = useState(null);
  const [formError, setFormError] = useState('');
  const [showSendFeedback, setShowSendFeedback] = useState(true);

  const selectedUser = useMemo(
    () => users.find((user) => user.id === recipientUserId) || null,
    [recipientUserId, users],
  );
  const filteredUsers = useMemo(() => {
    const normalizedQuery = userQuery.trim().toLocaleLowerCase();
    if (!normalizedQuery) return users;
    return users.filter((user) => (
      user.name.toLocaleLowerCase().includes(normalizedQuery)
      || user.email.toLocaleLowerCase().includes(normalizedQuery)
    ));
  }, [userQuery, users]);
  const activeUserCount = useMemo(
    () => users.filter((user) => user.status === 'active').length,
    [users],
  );
  const normalizedTitle = title.trim();
  const broadcastConfirmed = activeUserCount > 0 && confirmedCount === activeUserCount;
  const normalizedMessage = message.trim();
  const isBanner = presentation === 'banner';
  const messageLimit = isBanner ? BANNER_MESSAGE_LIMIT : 2000;
  const feedbackError = formError || (showSendFeedback ? error : '');

  function changeAudience(nextAudience) {
    if (isSending) return;
    setAudience(nextAudience);
    setConfirmedCount(null);
  }

  function dismissFeedback() {
    setFormError('');
    setShowSendFeedback(false);
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (isSending) return;

    if (audience === 'user' && (!selectedUser || !filteredUsers.includes(selectedUser))) {
      setFormError('请选择一位接收用户。');
      return;
    }
    if (!normalizedTitle) {
      setFormError('请填写通知标题。');
      return;
    }
    if (!normalizedMessage) {
      setFormError('请填写通知正文。');
      return;
    }
    if (isBanner && normalizedMessage.length > messageLimit) {
      setFormError(`横幅正文最多 ${messageLimit} 个字。`);
      return;
    }
    const buttonLabel = actionLabel.trim();
    const buttonPath = actionPath.trim();
    if (isBanner && (buttonLabel || buttonPath) && (!buttonLabel || !bannerActionHref(buttonPath))) {
      setFormError('请同时填写按钮文字和有效的 HTTPS 链接或站内路径。');
      return;
    }
    if (audience === 'all' && !broadcastConfirmed) {
      setFormError('发送全站通知前，请先确认接收范围。');
      return;
    }

    const payload = {
      presentation,
      audience,
      recipientUserId: audience === 'user' ? recipientUserId : null,
      ...(audience === 'all' ? { expectedRecipientCount: activeUserCount } : {}),
      title: normalizedTitle,
      message: normalizedMessage,
      ...(isBanner && buttonLabel ? { actionLabel: buttonLabel, actionPath: buttonPath } : {}),
      ...(isBanner && bannerColor ? { bannerColor } : {}),
    };
    setFormError('');
    setShowSendFeedback(true);
    const result = await onSend(payload);
    if (!result) return;

    setMessage('');
    setConfirmedCount(null);
  }

  const previewRecipient = audience === 'user' && selectedUser ? (
    <p className="admin-notification-preview-recipient">接收人：{selectedUser.name} · {selectedUser.email}</p>
  ) : null;

  const composer = (
    <section className="admin-card admin-notifications-panel" aria-labelledby="notification-compose-heading">
      <header className="admin-card-head">
        <h2 id="notification-compose-heading">{isBanner ? '编辑顶部横幅' : '编辑站内通知'}</h2>
      </header>

      <form className={`admin-notification-compose${isBanner ? ' is-banner' : ''}`} onChange={dismissFeedback} onSubmit={handleSubmit}>
        <div className="admin-notification-fields">
          <div className="admin-notification-delivery">
            <fieldset className="admin-notification-scope" disabled={isSending}>
              <legend>通知形式</legend>
              <div className="admin-notification-audience">
                {PRESENTATIONS.map(({ value, label, icon: Icon }) => (
                  <label key={value}>
                    <input
                      checked={presentation === value}
                      name="notification-presentation"
                      onChange={() => {
                        setPresentation(value);
                        setConfirmedCount(null);
                      }}
                      type="radio"
                      value={value}
                    />
                    <span><Icon aria-hidden="true" size={15} />{label}</span>
                  </label>
                ))}
              </div>
            </fieldset>

            <fieldset className="admin-notification-scope" disabled={isSending}>
              <legend>接收范围</legend>
              <div className="admin-notification-audience">
                {AUDIENCES.map(({ value, label, icon: Icon }) => (
                  <label key={value}>
                    <input
                      checked={audience === value}
                      name="notification-audience"
                      onChange={() => changeAudience(value)}
                      type="radio"
                      value={value}
                    />
                    <span><Icon aria-hidden="true" size={15} />{label}</span>
                  </label>
                ))}
              </div>
            </fieldset>
          </div>

          {audience === 'user' ? (
            <div className="admin-notification-recipient">
              <div className="admin-notification-field">
                <label htmlFor="notification-user-search">查找用户</label>
                <div className="admin-notification-search">
                  <Search aria-hidden="true" size={15} />
                  <input
                    disabled={isSending}
                    id="notification-user-search"
                    placeholder="搜索姓名或邮箱"
                    type="search"
                    value={userQuery}
                    onChange={(event) => {
                      const value = event.target.value;
                      setUserQuery(value);
                      const term = value.trim().toLocaleLowerCase();
                      if (selectedUser && term && ![selectedUser.email, selectedUser.name]
                        .some(text => text.toLocaleLowerCase().includes(term))) setRecipientUserId('');
                    }}
                  />
                </div>
              </div>
              <div className="admin-notification-field">
                <label htmlFor="notification-user-select">接收用户</label>
                <select
                  disabled={isSending}
                  id="notification-user-select"
                  value={recipientUserId}
                  onChange={(event) => setRecipientUserId(event.target.value)}
                >
                  <option value="">{filteredUsers.length ? '请选择用户' : '没有匹配的用户'}</option>
                  {filteredUsers.map((user) => (
                    <option key={user.id} value={user.id}>
                      {user.name} · {user.email}{user.status === 'active' ? '' : ' · 已停用'}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          ) : null}

          <div className="admin-notification-field admin-notification-text-field">
            <div className="admin-notification-field-head">
              <label htmlFor="notification-title">通知标题</label>
              <small>{title.length} / 80</small>
            </div>
            <input
              disabled={isSending}
              id="notification-title"
              maxLength={80}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          </div>

          <div className="admin-notification-field admin-notification-text-field">
            <div className="admin-notification-field-head">
              <label htmlFor="notification-message">通知正文</label>
              <small>{message.length} / {messageLimit}</small>
            </div>
            <textarea
              disabled={isSending}
              id="notification-message"
              maxLength={messageLimit}
              placeholder={isBanner ? '输入简短的横幅内容' : '输入通知内容'}
              rows={isBanner ? 3 : 6}
              value={message}
              onChange={(event) => setMessage(event.target.value)}
            />
          </div>

          {isBanner ? (
            <div className="admin-notification-field">
              <label htmlFor="notification-banner-color">横幅颜色</label>
              <div className="admin-notification-color">
                <input id="notification-banner-color" type="color" disabled={isSending}
                  value={bannerColor || DEFAULT_BANNER_COLOR} onChange={(event) => setBannerColor(event.target.value)} />
                <span>{bannerColor.toUpperCase() || '默认渐变'}</span>
                {bannerColor ? (
                  <button className="admin-link-button" type="button" disabled={isSending} onClick={() => {
                    setBannerColor('');
                    dismissFeedback();
                  }}>恢复默认</button>
                ) : null}
              </div>
            </div>
          ) : null}

          {isBanner ? (
            <fieldset className="admin-notification-scope" disabled={isSending}>
              <legend>跳转按钮（可选）</legend>
              <div className="admin-notification-recipient">
                <div className="admin-notification-field admin-notification-text-field">
                  <label htmlFor="notification-action-label">按钮文字</label>
                  <input id="notification-action-label" maxLength={24} placeholder="查看详情"
                    value={actionLabel} onChange={(event) => setActionLabel(event.target.value)} />
                </div>
                <div className="admin-notification-field admin-notification-text-field">
                  <label htmlFor="notification-action-path">跳转链接</label>
                  <input id="notification-action-path" maxLength={2048} placeholder="https://… 或 #/credits"
                    value={actionPath} onChange={(event) => setActionPath(event.target.value)} />
                </div>
              </div>
            </fieldset>
          ) : null}
        </div>

        {!isBanner ? (
          <aside className="admin-notification-preview" aria-labelledby="notification-preview-heading">
            <h3 id="notification-preview-heading">用户端预览</h3>
            <div className="admin-notification-preview-item">
              <span className="admin-notification-preview-icon" aria-hidden="true"><Megaphone size={17} /></span>
              <div>
                <strong>{normalizedTitle || '通知标题'}</strong>
                <p className={normalizedMessage ? undefined : 'is-placeholder'}>{normalizedMessage || '通知正文'}</p>
                <small>公告 · 刚刚</small>
              </div>
            </div>
            {previewRecipient}
          </aside>
        ) : null}

        <footer className="admin-notification-footer">
          {audience === 'all' ? (
            <label className="admin-notification-confirm">
              <input
                checked={broadcastConfirmed}
                disabled={isSending || !activeUserCount}
                type="checkbox"
                onChange={(event) => setConfirmedCount(event.target.checked ? activeUserCount : null)}
              />
              <span>确认发送给 {activeUserCount} 位正常账号</span>
            </label>
          ) : null}

          {feedbackError ? (
            <div className="admin-notification-feedback error" role="alert">
              <AlertTriangle aria-hidden="true" size={16} />
              <span>{feedbackError}</span>
            </div>
          ) : showSendFeedback && successMessage ? (
            <div className="admin-notification-feedback success" role="status">
              <Check aria-hidden="true" size={16} />
              <span>{successMessage}</span>
            </div>
          ) : null}

          <button className="primary-button admin-notification-send" disabled={isSending} type="submit">
            {isSending ? <Loader2 aria-hidden="true" className="spin" size={16} /> : <Send aria-hidden="true" size={16} />}
            {isSending ? '正在发送…' : `发送${audience === 'all' ? '全站' : ''}${isBanner ? '横幅' : '通知'}`}
          </button>
        </footer>
      </form>
    </section>
  );

  return (
    <>
      {composer}
      {isBanner ? (
        <div className="admin-card admin-banner-previews">
          <aside className="admin-notification-preview" aria-labelledby="notification-preview-heading">
            <h3 id="notification-preview-heading">用户端预览</h3>
            <NotificationBanner title={normalizedTitle || '通知标题'} message={normalizedMessage || '通知正文'}
              actionLabel={actionLabel.trim()} actionPath={actionPath.trim()} bannerColor={bannerColor} />
            {previewRecipient}
          </aside>
          <AdminSentBanners key={bannerListRevision} authToken={authToken} users={users} />
        </div>
      ) : null}
    </>
  );
}
