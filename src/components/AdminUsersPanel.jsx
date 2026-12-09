import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Check,
  Coins,
  Loader2,
  Plus,
  Shield,
  Users,
  X,
} from 'lucide-react';
import { DEFAULT_USER_SORT, nextUserSort, sortAdminUsers } from '../utils/adminUserSort';
import { formatDate, formatNumber } from '../utils/formatters';
import { isAdminRole, isSuperAdminRole, roleDisplayLabel } from '../utils/roles';
import '../styles/admin-users.css';

function SortableHeader({ field, label, sort, onSort, title }) {
  const active = sort.key === field;
  const ascending = active && sort.direction === 'asc';
  const Icon = active ? (ascending ? ArrowUp : ArrowDown) : ArrowUpDown;
  return (
    <span aria-sort={active ? (ascending ? 'ascending' : 'descending') : 'none'} role="columnheader">
      <button
        className={`user-sort-button ${active ? 'active' : ''}`}
        title={title}
        type="button"
        onClick={() => onSort(field)}
      >
        {label}
        <Icon aria-hidden="true" size={13} />
        <span className="visually-hidden">
          {active ? (ascending ? '，当前升序，点击改为降序' : '，当前降序，点击改为升序') : '，点击按此列排序'}
        </span>
      </button>
    </span>
  );
}

function UserAvatar({ url, name, email }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className="user-avatar" aria-hidden="true">
      {url && !failed ? (
        <img alt="" src={url} loading="lazy" decoding="async" onError={() => setFailed(true)} />
      ) : (name || email).slice(0, 1).toUpperCase()}
    </span>
  );
}

export default function AdminUsersPanel({
  actionKey,
  canManageRoles = false,
  canSelfGrant = false,
  currentUserId = '',
  error,
  grantError,
  grantMessage,
  isLoading,
  onGrant,
  onRoleChange,
  users,
}) {
  const [selectedUser, setSelectedUser] = useState(null);
  const [amount, setAmount] = useState('100');
  const [reason, setReason] = useState('管理员手动加分');
  const [formError, setFormError] = useState('');
  const [sort, setSort] = useState(DEFAULT_USER_SORT);
  const sortedUsers = useMemo(() => sortAdminUsers(users, sort), [users, sort]);
  const handleSort = (field) => setSort((current) => nextUserSort(current, field));
  const amountId = useId();
  const reasonId = useId();
  const amountInputRef = useRef(null);
  const isSubmitting = selectedUser && actionKey === `user-grant:${selectedUser.id}`;

  useEffect(() => {
    if (!selectedUser) return undefined;
    amountInputRef.current?.focus();
    function handleKeyDown(event) {
      if (event.key === 'Escape' && !isSubmitting) setSelectedUser(null);
    }
    globalThis.addEventListener('keydown', handleKeyDown);
    return () => globalThis.removeEventListener('keydown', handleKeyDown);
  }, [isSubmitting, selectedUser]);

  function openGrant(user) {
    setSelectedUser(user);
    setAmount('100');
    setReason('管理员手动加分');
    setFormError('');
  }

  function closeGrant() {
    if (!isSubmitting) setSelectedUser(null);
  }

  async function handleSubmit(event) {
    event.preventDefault();
    const numericAmount = Number(amount);
    if (!Number.isInteger(numericAmount) || numericAmount < 1 || numericAmount > 1_000_000) {
      setFormError('请输入 1 到 1,000,000 之间的整数积分。');
      return;
    }
    if (reason.trim().length < 2) {
      setFormError('请填写本次加分原因。');
      return;
    }
    setFormError('');
    const result = await onGrant({
      userId: selectedUser.id,
      amount: numericAmount,
      reason: reason.trim(),
    });
    if (result) setSelectedUser(null);
  }

  return (
    <section className="admin-panel admin-users-panel">
      <div className="section-heading">
        <span>
          <Users size={18} />
          用户列表
        </span>
        <small>{isLoading ? '同步中...' : `${users.length} 位用户`}</small>
      </div>

      {error || grantError ? (
        <div className="admin-user-message error" role="alert">
          <AlertTriangle size={16} />
          <span>{grantError || error}</span>
        </div>
      ) : null}
      {grantMessage ? (
        <div className="admin-user-message success" role="status">
          <Check size={16} />
          <span>{grantMessage}</span>
        </div>
      ) : null}

      <div className="user-table admin-user-table" role="region" aria-label="用户列表" tabIndex={0}>
        <div className="user-row user-row-head">
          <span>用户</span>
          <span>角色</span>
          <span>状态</span>
          <SortableHeader field="credits" label="积分" sort={sort} onSort={handleSort} />
          <SortableHeader field="recharge" label="充值" sort={sort} onSort={handleSort} title="按累计充值金额排序，金额相同时按次数" />
          <span title="累计成功登录次数，注册后自动登录计一次">登录次数</span>
          <SortableHeader field="createdAt" label="注册时间" sort={sort} onSort={handleSort} />
          <SortableHeader
            field="lastActive"
            label="最近活跃"
            sort={sort}
            onSort={handleSort}
            title="最近一次访问会话或提交操作的记录"
          />
          <span>操作</span>
        </div>
        {sortedUsers.map((userItem) => {
          const isSelf = Boolean(currentUserId && userItem.id === currentUserId);
          const isTargetSuperAdmin = isSuperAdminRole(userItem.role);
          const canGrantUser = canSelfGrant || !isSelf;
          const canToggleRole = Boolean(canManageRoles && onRoleChange && !isTargetSuperAdmin && !isSelf);
          const nextRole = userItem.role === 'admin' ? 'user' : 'admin';
          const isRoleUpdating = actionKey === `user-role:${userItem.id}`;
          const lastActiveAt = userItem.lastActiveAt ?? userItem.lastLoginAt;
          const roleClassName = isTargetSuperAdmin
            ? 'super-admin'
            : isAdminRole(userItem.role)
              ? 'admin'
              : '';
          return (
            <div className="user-row" key={userItem.id}>
              <span className="user-identity">
                <UserAvatar
                  key={userItem.avatarUrl}
                  url={userItem.avatarUrl}
                  name={userItem.name}
                  email={userItem.email}
                />
                <span>
                  <strong>{userItem.name}</strong>
                  <small>{userItem.email}</small>
                </span>
              </span>
              <em className={`role-badge ${roleClassName}`}>
                {roleDisplayLabel(userItem.role)}
              </em>
              <em className={`status-badge ${userItem.status === 'active' ? 'active' : 'locked'}`}>
                {userItem.status === 'active' ? '正常' : '停用'}
              </em>
              <em className="user-credit-balance" data-label="积分">{formatNumber(userItem.creditBalance ?? 0)}</em>
              <em data-label="充值">
                {formatNumber(userItem.rechargeCount ?? 0)} 次
                <small>{formatNumber(userItem.lifetimeRechargeCny ?? 0)} 元</small>
              </em>
              <em data-label="登录次数">{formatNumber(userItem.loginCount ?? 0)}</em>
              <em data-label="注册时间">{formatDate(userItem.createdAt)}</em>
              <em data-label="最近活跃">{lastActiveAt ? formatDate(lastActiveAt) : '暂无记录'}</em>
              <div className="user-row-actions">
                {canGrantUser ? (
                  <button
                    className="user-credit-grant-button"
                    disabled={Boolean(actionKey)}
                    type="button"
                    onClick={() => openGrant(userItem)}
                  >
                    <Plus size={15} />
                    加积分
                  </button>
                ) : (
                  <span className="user-action-muted" title="只有超级管理员才能给自己增加积分">
                    不可自充
                  </span>
                )}
                {canToggleRole ? (
                  <button
                    className={`user-role-toggle-button ${userItem.role === 'admin' ? 'demote' : 'promote'}`}
                    disabled={Boolean(actionKey)}
                    type="button"
                    onClick={() => onRoleChange({ userId: userItem.id, role: nextRole })}
                  >
                    {isRoleUpdating ? <Loader2 className="spin" size={14} /> : <Shield size={14} />}
                    {userItem.role === 'admin' ? '取消管理员' : '设为管理员'}
                  </button>
                ) : null}
              </div>
            </div>
          );
        })}
      </div>

      {/* Out of the panel: its blur makes it the containing block of fixed children. */}
      {selectedUser ? createPortal(
        <div
          className="admin-user-grant-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) closeGrant();
          }}
        >
          <section
            aria-labelledby="admin-user-grant-title"
            aria-modal="true"
            className="admin-user-grant-dialog"
            role="dialog"
          >
            <header>
              <span><Coins size={20} /></span>
              <div>
                <small>管理员加积分</small>
                <h2 id="admin-user-grant-title">{selectedUser.name}</h2>
                <p>{selectedUser.email}</p>
              </div>
              <button aria-label="关闭加积分窗口" disabled={isSubmitting} type="button" onClick={closeGrant}>
                <X size={18} />
              </button>
            </header>
            <div className="admin-user-grant-balance">
              <span>当前积分</span>
              <strong>{formatNumber(selectedUser.creditBalance ?? 0)}</strong>
            </div>
            <form onSubmit={handleSubmit}>
              <label htmlFor={amountId}>增加积分</label>
              <input
                id={amountId}
                ref={amountInputRef}
                max="1000000"
                min="1"
                step="1"
                type="number"
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
              />
              <label htmlFor={reasonId}>操作原因</label>
              <input
                id={reasonId}
                maxLength="200"
                type="text"
                value={reason}
                onChange={(event) => setReason(event.target.value)}
              />
              {formError ? <div className="admin-user-grant-error" role="alert">{formError}</div> : null}
              <p>确认后积分立即到账，并记录操作管理员、目标用户及原因。</p>
              <div className="admin-user-grant-actions">
                <button disabled={isSubmitting} type="button" onClick={closeGrant}>取消</button>
                <button className="primary" disabled={isSubmitting} type="submit">
                  {isSubmitting ? <Loader2 className="spin" size={16} /> : <Plus size={16} />}
                  {isSubmitting ? '正在加分...' : '确认加积分'}
                </button>
              </div>
            </form>
          </section>
        </div>,
        document.querySelector('.admin-shell') || document.body,
      ) : null}
    </section>
  );
}
