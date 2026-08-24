import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  BellRing,
  Check,
  Loader2,
  Search,
  Send,
  UserRound,
  UsersRound,
} from 'lucide-react';
import '../styles/admin-notifications.css';

const DEFAULT_TITLE = 'Dreamina Studio 通知';

export default function AdminNotificationsPanel({
  error,
  isSending,
  message: successMessage,
  onSend,
  users,
}) {
  const [audience, setAudience] = useState('user');
  const [recipientUserId, setRecipientUserId] = useState('');
  const [userQuery, setUserQuery] = useState('');
  const [title, setTitle] = useState(DEFAULT_TITLE);
  const [message, setMessage] = useState('');
  const [broadcastConfirmed, setBroadcastConfirmed] = useState(false);
  const [formError, setFormError] = useState('');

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
  const selectableUsers = useMemo(() => {
    if (!selectedUser || filteredUsers.some((user) => user.id === selectedUser.id)) {
      return filteredUsers;
    }
    return [selectedUser, ...filteredUsers];
  }, [filteredUsers, selectedUser]);
  const activeUserCount = useMemo(
    () => users.filter((user) => user.status === 'active').length,
    [users],
  );

  function changeAudience(nextAudience) {
    if (isSending) return;
    setAudience(nextAudience);
    setBroadcastConfirmed(false);
    setFormError('');
  }

  async function handleSubmit(event) {
    event.preventDefault();
    const normalizedTitle = title.trim();
    const normalizedMessage = message.trim();

    if (audience === 'user' && !recipientUserId) {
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
    if (audience === 'all' && !broadcastConfirmed) {
      setFormError('发送全站通知前，请先确认接收范围。');
      return;
    }

    const payload = {
      audience,
      recipientUserId: audience === 'user' ? recipientUserId : null,
      title: normalizedTitle,
      message: normalizedMessage,
    };
    setFormError('');
    const result = await onSend(payload);
    if (!result) return;

    setMessage('');
    setBroadcastConfirmed(false);
  }

  return (
    <section className="admin-panel admin-notifications-panel">
      <div className="section-heading">
        <span>
          <BellRing size={18} />
          发送站内通知
        </span>
        <small>消息会实时出现在用户的通知中心</small>
      </div>

      {error || formError ? (
        <div className="admin-notification-feedback error" role="alert">
          <AlertTriangle size={16} />
          <span>{formError || error}</span>
        </div>
      ) : null}
      {successMessage ? (
        <div className="admin-notification-feedback success" role="status">
          <Check size={16} />
          <span>{successMessage}</span>
        </div>
      ) : null}

      <form className="admin-notification-compose" onSubmit={handleSubmit}>
        <div className="admin-notification-fields">
          <fieldset>
            <legend>接收范围</legend>
            <div className="admin-notification-audience" aria-label="通知接收范围">
              <button
                className={audience === 'user' ? 'active' : ''}
                disabled={isSending}
                onClick={() => changeAudience('user')}
                type="button"
              >
                <UserRound size={16} />
                指定用户
              </button>
              <button
                className={audience === 'all' ? 'active' : ''}
                disabled={isSending}
                onClick={() => changeAudience('all')}
                type="button"
              >
                <UsersRound size={16} />
                全站用户
              </button>
            </div>
          </fieldset>

          {audience === 'user' ? (
            <div className="admin-notification-recipient">
              <label htmlFor="notification-user-search">查找用户</label>
              <div className="admin-notification-search">
                <Search size={16} />
                <input
                  disabled={isSending}
                  id="notification-user-search"
                  placeholder="搜索姓名或邮箱"
                  type="search"
                  value={userQuery}
                  onChange={(event) => setUserQuery(event.target.value)}
                />
              </div>
              <label htmlFor="notification-user-select">接收用户</label>
              <select
                disabled={isSending}
                id="notification-user-select"
                value={recipientUserId}
                onChange={(event) => setRecipientUserId(event.target.value)}
              >
                <option value="">请选择用户</option>
                {selectableUsers.map((user) => (
                  <option key={user.id} value={user.id}>
                    {user.name} · {user.email}{user.status === 'active' ? '' : ' · 已停用'}
                  </option>
                ))}
              </select>
              <small>
                {filteredUsers.length
                  ? `当前匹配 ${filteredUsers.length} 位用户`
                  : '没有匹配的用户'}
              </small>
            </div>
          ) : (
            <div className="admin-notification-broadcast-scope">
              <UsersRound size={20} />
              <div>
                <strong>{activeUserCount} 位正常账号</strong>
                <span>停用账号不会接收本次公共通知。</span>
              </div>
            </div>
          )}

          <label className="admin-notification-text-field" htmlFor="notification-title">
            <span>通知标题</span>
            <input
              disabled={isSending}
              id="notification-title"
              maxLength={80}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
            <small>{title.length} / 80</small>
          </label>

          <label className="admin-notification-text-field" htmlFor="notification-message">
            <span>通知正文</span>
            <textarea
              disabled={isSending}
              id="notification-message"
              maxLength={2000}
              placeholder="填写要发送给用户的完整内容"
              rows={7}
              value={message}
              onChange={(event) => setMessage(event.target.value)}
            />
            <small>{message.length} / 2000</small>
          </label>

          {audience === 'all' ? (
            <label className="admin-notification-confirm">
              <input
                checked={broadcastConfirmed}
                disabled={isSending}
                type="checkbox"
                onChange={(event) => setBroadcastConfirmed(event.target.checked)}
              />
              <span>我确认将此通知发送给全部 {activeUserCount} 位正常账号</span>
            </label>
          ) : null}

          <button className="primary-button admin-notification-send" disabled={isSending} type="submit">
            {isSending ? <Loader2 className="spin" size={17} /> : <Send size={17} />}
            {isSending ? '正在发送...' : audience === 'all' ? '发送全站通知' : '发送给指定用户'}
          </button>
        </div>

        <aside className="admin-notification-preview" aria-label="通知预览">
          <span>用户端预览</span>
          <div>
            <i><BellRing size={18} /></i>
            <section>
              <strong>{title.trim() || '通知标题'}</strong>
              <p>{message.trim() || '通知正文将在这里显示。'}</p>
              <small>刚刚</small>
            </section>
          </div>
          <p>
            {audience === 'all'
              ? `将发送给 ${activeUserCount} 位正常账号`
              : selectedUser
                ? `接收人：${selectedUser.name} · ${selectedUser.email}`
                : '尚未选择接收用户'}
          </p>
        </aside>
      </form>
    </section>
  );
}
