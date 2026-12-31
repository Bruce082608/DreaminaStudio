import { useEffect, useState } from 'react';
import { apiRequest } from '../utils/api';
import { formatNotificationTimestamp } from '../utils/notificationFormat';
import { NotificationBanner } from './SiteNotificationBanner';

const PAGE_SIZE = 10;

export default function AdminSentBanners({ authToken, users }) {
  const [offset, setOffset] = useState(0);
  const [selectedId, setSelectedId] = useState('');
  const [result, setResult] = useState(null);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest(`/admin/notifications/banners?limit=${PAGE_SIZE}&offset=${offset}`, {
      authToken, cache: 'no-store', signal: controller.signal,
    }).then((page) => {
      if (!controller.signal.aborted) setResult(page);
    }).catch(() => {
      if (!controller.signal.aborted) setResult({ error: true });
    });
    return () => controller.abort();
  }, [authToken, offset, retry]);

  function changePage(nextOffset) {
    setResult(null);
    setOffset(nextOffset);
    setSelectedId('');
  }

  const banner = result?.items?.find((item) => item.batchId === selectedId) || result?.items?.[0];
  const recipient = banner?.recipientUserId && users.find((user) => user.id === banner.recipientUserId);

  return (
    <section className="admin-notification-preview admin-sent-banners" aria-labelledby="admin-sent-banners-heading">
      <h3 id="admin-sent-banners-heading">已发送横幅</h3>
      {result === null ? <p className="admin-notification-preview-recipient">正在加载横幅…</p> : null}
      {result?.error ? (
        <div className="admin-sent-banners-controls">
          <p className="admin-notification-preview-recipient" role="alert">已发送横幅加载失败。</p>
          <button className="admin-link-button" type="button" onClick={() => {
            setResult(null);
            setRetry((current) => current + 1);
          }}>重试</button>
        </div>
      ) : null}
      {result?.items?.length === 0 ? <p className="admin-notification-preview-recipient">暂无已发送横幅。</p> : null}
      {banner ? (
        <>
          <div className="admin-notification-field admin-sent-banner-select">
            <select aria-label="选择已发送横幅" value={banner.batchId} onChange={(event) => setSelectedId(event.target.value)}>
              {result.items.map((item) => (
                <option key={item.batchId} value={item.batchId}>
                  {item.title} · {formatNotificationTimestamp(item.sentAt)}
                </option>
              ))}
            </select>
          </div>
          <NotificationBanner {...banner} />
          <p className="admin-notification-preview-recipient">
            {recipient ? `${recipient.name} · ${recipient.email}` : `已发送给 ${banner.notifiedUsers} 位用户`}
            {' · '}{banner.pendingUsers} 位未关闭
          </p>
        </>
      ) : null}
      {offset > 0 || result?.hasMore ? (
        <div className="admin-sent-banners-controls">
          <button className="secondary-link-button" type="button" disabled={offset === 0 || result === null}
            onClick={() => changePage(offset - PAGE_SIZE)}>上一页</button>
          <button className="secondary-link-button" type="button" disabled={!result?.hasMore}
            onClick={() => changePage(offset + PAGE_SIZE)}>下一页</button>
        </div>
      ) : null}
    </section>
  );
}
