import { useEffect, useRef, useState } from 'react';
import { Laptop, Loader2, LogOut, Smartphone } from 'lucide-react';
import { formatDate } from '../../utils/formatters';
import { deviceLabel } from '../../utils/deviceLabel';
import { ProfileSection, StatusLine } from './ProfileParts';

const CONFIRM_SECONDS = 5;
const MOBILE = /iPhone|iPad|iPod|Android|HarmonyOS|Mobile/;

/** Sign out everywhere else, and the recent sign-ins for this account. */
export default function DevicesCard({ error, id, logins, onRevoke }) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);
  const timerRef = useRef(null);

  useEffect(() => () => clearTimeout(timerRef.current), []);

  async function handleRevoke() {
    if (!confirming) {
      setConfirming(true);
      setStatus(null);
      clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => setConfirming(false), CONFIRM_SECONDS * 1000);
      return;
    }
    clearTimeout(timerRef.current);
    setConfirming(false);
    setBusy(true);
    try {
      await onRevoke();
      setStatus({ tone: 'success', text: '其他设备已退出登录，当前设备保持登录' });
    } catch (requestError) {
      setStatus({ tone: 'error', text: requestError.message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <ProfileSection description="发现不认识的登录记录时，可以让其他设备全部退出，再修改密码。" id={id} title="登录设备">
      <div className="profile-row profile-revoke-row">
        <div className="profile-row-label">
          <span>退出其他设备</span>
          <small>其他浏览器和设备需要重新登录，当前设备不受影响</small>
        </div>
        <div className="profile-row-control">
          <button
            className={`profile-secondary${confirming ? ' is-danger' : ''}`}
            disabled={busy}
            onClick={handleRevoke}
            type="button"
          >
            {busy ? <Loader2 className="spin" size={15} /> : <LogOut size={15} />}
            {busy ? '处理中' : confirming ? '再点一次确认' : '退出其他设备'}
          </button>
        </div>
      </div>
      {status ? <div className="profile-inline-status"><StatusLine status={status} /></div> : null}
      <div className="profile-logins">
        <h3>最近登录</h3>
        {error ? <p className="profile-loading is-error" role="alert">{error}</p> : null}
        {!error && !logins ? <p className="profile-loading" role="status"><Loader2 className="spin" size={15} />正在读取登录记录</p> : null}
        {logins && !logins.length ? <p className="profile-loading">暂无登录记录，下次登录后会显示在这里。</p> : null}
        {logins?.length ? (
          <ul>
            {logins.map((login, index) => {
              const Icon = MOBILE.test(login.userAgent) ? Smartphone : Laptop;
              return (
                <li key={login.id}>
                  <Icon aria-hidden="true" size={17} />
                  <div>
                    <strong>
                      {deviceLabel(login.userAgent)}
                      {index === 0 ? <em>最近</em> : null}
                    </strong>
                    <span>{login.ip || '未知 IP'}{login.method === 'register' ? ' · 注册' : ''}</span>
                  </div>
                  <time dateTime={new Date(login.createdAt * 1000).toISOString()}>{formatDate(login.createdAt)}</time>
                </li>
              );
            })}
          </ul>
        ) : null}
      </div>
    </ProfileSection>
  );
}
