import { useId, useState } from 'react';
import { ProfileSection, SaveFooter, Switch } from './ProfileParts';

const DEFAULT_PREFERENCES = { taskCompleted: true, taskFailed: true, lowBalance: true };
const MAX_THRESHOLD = 1000000;

const OPTIONS = [
  { key: 'taskCompleted', label: '任务完成', hint: '视频或图片生成完成时提醒' },
  { key: 'taskFailed', label: '任务失败', hint: '生成失败、且不再自动重试时提醒' },
];

/** Which optional notices arrive in the bell, and the low-balance line. */
export default function NotificationSettingsCard({ id, onSave, settings }) {
  const fieldId = useId();
  const saved = {
    notifications: { ...DEFAULT_PREFERENCES, ...(settings?.notifications || {}) },
    threshold: String(settings?.lowBalanceThreshold ?? 100),
  };
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);
  // Re-reading a failed section can also refresh settings from another device.
  // Keep only local edits so untouched fields follow the server's new values.
  const form = {
    notifications: { ...saved.notifications, ...draft?.notifications },
    threshold: draft?.threshold ?? saved.threshold,
  };
  const threshold = Number(form.threshold);
  const thresholdValid = /^\d+$/.test(form.threshold) && threshold <= MAX_THRESHOLD;
  const notificationEdits = Object.entries(draft?.notifications || {})
    .filter(([key, value]) => value !== saved.notifications[key]);
  const notificationsChanged = notificationEdits.length > 0;
  const thresholdChanged = thresholdValid && threshold !== Number(saved.threshold);
  const changed = notificationsChanged || thresholdChanged || (form.notifications.lowBalance && !thresholdValid);

  function toggle(key, value) {
    setStatus(null);
    const notifications = { ...draft?.notifications };
    if (value === saved.notifications[key]) delete notifications[key];
    else notifications[key] = value;
    setDraft({ ...draft, notifications });
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (busy || !changed) return;
    if (form.notifications.lowBalance && !thresholdValid) {
      setStatus({ tone: 'error', text: '提醒线请填写 0 到 1,000,000 之间的整数。' });
      return;
    }
    setBusy(true);
    setStatus(null);
    try {
      await onSave({
        ...(notificationsChanged && {
          notifications: settings?.supportsNotificationPatch === true
            ? Object.fromEntries(notificationEdits) : form.notifications,
        }),
        ...(thresholdChanged && { lowBalanceThreshold: threshold }),
      });
      setDraft((current) => current === draft ? null : current);
      setStatus({ tone: 'success', text: '通知设置已保存' });
    } catch (requestError) {
      setStatus({ tone: 'error', text: requestError.message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <ProfileSection
      description="选择要在通知中心收到的提醒。系统公告和服务通知始终会发送。"
      id={id}
      onSubmit={handleSubmit}
      title="通知设置"
    >
      {OPTIONS.map((option) => (
        <div className="profile-row profile-toggle-row" key={option.key}>
          <div className="profile-row-label">
            <span id={`${fieldId}-${option.key}`}>{option.label}</span>
            <small>{option.hint}</small>
          </div>
          <div className="profile-row-control">
            <Switch
              checked={form.notifications[option.key]}
              disabled={busy}
              label={option.label}
              onChange={(value) => toggle(option.key, value)}
            />
          </div>
        </div>
      ))}
      <div className="profile-row profile-toggle-row">
        <div className="profile-row-label">
          <span>积分不足</span>
          <small className="profile-threshold">
            余额低于
            <input
              aria-label="积分不足提醒线"
              disabled={busy || !form.notifications.lowBalance}
              inputMode="numeric"
              maxLength={7}
              onChange={(event) => {
                setStatus(null);
                const value = event.target.value.replace(/[^\d]/g, '');
                setDraft({ ...draft, threshold: value === saved.threshold ? undefined : value });
              }}
              value={form.threshold}
            />
            积分时提醒
          </small>
        </div>
        <div className="profile-row-control">
          <Switch
            checked={form.notifications.lowBalance}
            disabled={busy}
            label="积分不足"
            onChange={(value) => toggle('lowBalance', value)}
          />
        </div>
      </div>
      <SaveFooter busy={busy} disabled={!changed} status={status} />
    </ProfileSection>
  );
}
