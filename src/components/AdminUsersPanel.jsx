import { useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Check,
  Coins,
  Loader2,
  LogOut,
  Plus,
  Search,
  Shield,
  Users,
  X,
} from 'lucide-react';
import ModalLayer from './ModalLayer';
import { DEFAULT_USER_SORT, nextUserSort, sortAdminUsers } from '../utils/adminUserSort';
import { formatDate, formatNumber } from '../utils/formatters';
import { isAdminRole, isSuperAdminRole, roleDisplayLabel } from '../utils/roles';
import '../styles/admin-users.css';

const USER_PAGE_SIZE = 25;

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
      ) : Array.from(name || email || '?')[0].toUpperCase()}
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
  onRevoke,
  onClearFeedback,
  users,
}) {
  const [selectedUser, setSelectedUser] = useState(null);
  const [operation, setOperation] = useState('grant');
  const [search, setSearch] = useState('');
  const [role, setRole] = useState('all');
  const [status, setStatus] = useState('all');
  const [page, setPage] = useState(0);
  const [amount, setAmount] = useState('100');
  const [reason, setReason] = useState('管理员手动加分');
  const [formError, setFormError] = useState('');
  const [sort, setSort] = useState(DEFAULT_USER_SORT);
  const sortedUsers = useMemo(() => {
    const term = search.trim().toLowerCase();
    const matched = users.filter((user) =>
      (role === 'all' || user.role === role)
      && (status === 'all' || (status === 'active') === (user.status === 'active'))
      && (!term || [user.email, user.name, user.id].some(value => value?.toLowerCase().includes(term))));
    return sortAdminUsers(matched, sort);
  }, [users, sort, search, role, status]);
  const totalPages = Math.max(1, Math.ceil(sortedUsers.length / USER_PAGE_SIZE));
  const currentPage = Math.min(page, totalPages - 1);
  const visibleUsers = sortedUsers.slice(currentPage * USER_PAGE_SIZE, (currentPage + 1) * USER_PAGE_SIZE);
  const listTop = useRef(null);
  const table = useRef(null);
  useLayoutEffect(() => {
    // The native desktop client scrolls inside the table itself.
    table.current?.scrollTo({ top: 0, left: 0 });
  }, [currentPage, sort, role, status, search]);
  const handleSort = (field) => { setPage(0); setSort((current) => nextUserSort(current, field)); };
  function turnPage(next) {
    setPage(next);
    listTop.current?.scrollIntoView({ block: 'start' });
  }
  const amountId = useId();
  const reasonId = useId();
  const amountInputRef = useRef(null);
  const isSubmitting = Boolean(selectedUser && actionKey);
  const granting = operation === 'grant';
  const promoting = operation === 'role' && selectedUser?.role !== 'admin';
  const operationLabel = granting ? '加积分' : operation === 'revoke' ? '退出所有设备' : promoting ? '设为管理员' : '取消管理员';

  function openAction(user, kind) {
    onClearFeedback?.();
    setOperation(kind);
    setSelectedUser(user);
    setAmount('100');
    setReason('管理员手动加分');
    setFormError('');
  }

  function closeAction() {
    if (!isSubmitting) setSelectedUser(null);
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (isSubmitting || !selectedUser) return;
    if (!granting) {
      const result = operation === 'revoke' ? await onRevoke(selectedUser)
        : await onRoleChange({ userId: selectedUser.id, role: promoting ? 'admin' : 'user' });
      if (result) setSelectedUser(null);
      return;
    }
    const numericAmount = Number(amount);
    if (!Number.isInteger(numericAmount) || numericAmount < 1 || numericAmount > 1_000_000) {
      setFormError('请输入 1 到 1,000,000 之间的整数积分。');
      return;
    }
    if (Array.from(reason.trim()).length < 2) {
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
    <section className="admin-panel admin-users-panel" ref={listTop}>
      <div className="section-heading">
        <span>
          <Users size={18} />
          用户列表
        </span>
        <small aria-live="polite">{isLoading ? '同步中…' : sortedUsers.length === users.length
          ? `${users.length} 位用户` : `匹配 ${sortedUsers.length} / ${users.length} 位用户`}</small>
      </div>

      <div className="admin-task-filters admin-user-filters">
        <label className="admin-search-field">
          <Search size={15} aria-hidden="true" />
          <input type="search" aria-label="搜索用户" placeholder="搜索昵称、邮箱或用户 ID" value={search}
            onChange={event => { setSearch(event.target.value); setPage(0); }} />
        </label>
        <select value={role} aria-label="筛选用户角色" onChange={event => { setRole(event.target.value); setPage(0); }}>
          <option value="all">全部角色</option>
          <option value="user">普通用户</option>
          <option value="admin">管理员</option>
          <option value="super_admin">超级管理员</option>
        </select>
        <select value={status} aria-label="筛选账号状态" onChange={event => { setStatus(event.target.value); setPage(0); }}>
          <option value="all">全部状态</option>
          <option value="active">正常</option>
          <option value="disabled">已停用</option>
        </select>
      </div>
      {error || (!selectedUser && grantError) ? (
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

      <div className="user-table admin-user-table" role="region" aria-label="用户列表" tabIndex={0} ref={table}>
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
        {visibleUsers.map((userItem) => {
          const isSelf = Boolean(currentUserId && userItem.id === currentUserId);
          const isTargetSuperAdmin = isSuperAdminRole(userItem.role);
          const canGrantUser = canSelfGrant || !isSelf;
          const canToggleRole = Boolean(canManageRoles && onRoleChange && !isTargetSuperAdmin && !isSelf);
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
                    onClick={() => openAction(userItem, 'grant')}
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
                    onClick={() => openAction(userItem, 'role')}
                  >
                    {isRoleUpdating ? <Loader2 className="spin" size={14} /> : <Shield size={14} />}
                    {userItem.role === 'admin' ? '取消管理员' : '设为管理员'}
                  </button>
                ) : null}
                {!isSelf && !isTargetSuperAdmin && onRevoke ? (
                  <button type="button" className="user-device-button" disabled={Boolean(actionKey)}
                    title="退出所有设备" aria-label={`让 ${userItem.email} 退出所有设备`}
                    onClick={() => openAction(userItem, 'revoke')}>
                    <LogOut size={15} /><span>退出设备</span>
                  </button>
                ) : null}
              </div>
            </div>
          );
        })}
        {!visibleUsers.length && !isLoading && !error ? (
          <div className="admin-empty">
            <span>{users.length ? '没有符合筛选条件的用户。' : '暂无用户记录。'}</span>
            {users.length ? <button className="admin-link-button" type="button" onClick={() => {
              setRole('all'); setStatus('all'); setSearch(''); setPage(0);
            }}>清除筛选</button> : null}
          </div>
        ) : null}
      </div>
      {totalPages > 1 ? <nav className="admin-task-pager" aria-label="用户翻页">
        <span>第 {currentPage + 1} / {totalPages} 页</span>
        <button className="ghost-button" type="button" disabled={currentPage === 0} onClick={() => turnPage(currentPage - 1)}>上一页</button>
        <button className="ghost-button" type="button" disabled={currentPage + 1 === totalPages} onClick={() => turnPage(currentPage + 1)}>下一页</button>
      </nav> : null}

      {/* Out of the panel: its blur makes it the containing block of fixed children. */}
      {selectedUser ? createPortal(
        <ModalLayer
          className="admin-user-grant-backdrop"
          onDismiss={closeAction}
          initialFocus={granting ? amountInputRef : undefined}
          aria-labelledby="admin-user-grant-label admin-user-grant-title"
        >
          <section className="admin-user-grant-dialog">
            <header>
              <span>{granting ? <Coins size={20} /> : operation === 'role' ? <Shield size={20} /> : <LogOut size={20} />}</span>
              <div>
                <small id="admin-user-grant-label">{granting ? '管理员加积分' : operationLabel}</small>
                <h2 id="admin-user-grant-title">{selectedUser.name}</h2>
                <p>{selectedUser.email}</p>
              </div>
              <button aria-label={`关闭${operationLabel}窗口`} disabled={isSubmitting} type="button" onClick={closeAction}>
                <X size={18} />
              </button>
            </header>
            {granting ? <div className="admin-user-grant-balance">
              <span>当前积分</span>
              <strong>{formatNumber(selectedUser.creditBalance ?? 0)}</strong>
            </div> : null}
            <form onSubmit={handleSubmit} noValidate>
              {granting ? <>
              <label htmlFor={amountId}>增加积分</label>
              <input
                id={amountId}
                ref={amountInputRef}
                max="1000000"
                min="1"
                step="1"
                type="number"
                readOnly={isSubmitting}
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
              />
              <label htmlFor={reasonId}>操作原因</label>
              <input
                id={reasonId}
                maxLength="200"
                type="text"
                readOnly={isSubmitting}
                value={reason}
                onChange={(event) => setReason(event.target.value)}
              />
              <p>确认后积分立即到账，并记录操作管理员、目标用户及原因。</p>
              </> : <p className="admin-user-confirm">{operation === 'revoke'
                ? '此账号在所有浏览器和设备上的登录将失效，用户需要重新登录。已提交的任务会继续执行。'
                : promoting ? '该用户将获得管理后台权限，可管理用户积分、站点开关并发送通知。'
                  : '该账号将恢复为普通用户，失去管理员权限。已有作品和积分会保留。'}</p>}
              {formError || grantError ? <div className="admin-user-grant-error" role="alert">{formError || grantError}</div> : null}
              <div className="admin-user-grant-actions">
                <button disabled={isSubmitting} type="button" onClick={closeAction}>取消</button>
                <button className="primary" disabled={isSubmitting} type="submit">
                  {isSubmitting ? <Loader2 className="spin" size={16} /> : granting ? <Plus size={16} /> : null}
                  {isSubmitting ? '处理中…' : `确认${operationLabel}`}
                </button>
              </div>
            </form>
          </section>
        </ModalLayer>,
        document.querySelector('.admin-shell') || document.body,
      ) : null}
    </section>
  );
}
