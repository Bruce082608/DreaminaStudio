import { useId, useState } from 'react';
import { ProfileSection, SaveFooter, SettingRow } from './ProfileParts';

const MIN_PASSWORD_LENGTH = 8;

export default function PasswordCard({ id, onUpdate }) {
  const fieldId = useId();
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);
  const ready = Boolean(currentPassword && newPassword && confirmPassword);

  async function handleSubmit(event) {
    event.preventDefault();
    if (busy) return;
    if (Array.from(newPassword).length < MIN_PASSWORD_LENGTH) {
      setStatus({ tone: 'error', text: `新密码至少需要 ${MIN_PASSWORD_LENGTH} 个字符。` });
      return;
    }
    if (!newPassword.trim()) {
      setStatus({ tone: 'error', text: '新密码不能全为空格。' });
      return;
    }
    if (newPassword !== confirmPassword) {
      setStatus({ tone: 'error', text: '两次输入的新密码不一致。' });
      return;
    }
    setBusy(true);
    setStatus(null);
    try {
      await onUpdate({ currentPassword, newPassword });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setStatus({ tone: 'success', text: '密码已更新，下次登录请使用新密码' });
    } catch (requestError) {
      setStatus({ tone: 'error', text: requestError.message });
    } finally {
      setBusy(false);
    }
  }

  const ids = { current: `${fieldId}-current`, next: `${fieldId}-next`, confirm: `${fieldId}-confirm` };
  return (
    <ProfileSection description="修改后，其他设备需使用新密码重新登录。" id={id} onSubmit={handleSubmit} title="登录密码">
      <SettingRow htmlFor={ids.current} label="当前密码">
        <input autoComplete="current-password" id={ids.current} maxLength={128} onChange={(event) => setCurrentPassword(event.target.value)} type="password" value={currentPassword} />
      </SettingRow>
      <SettingRow htmlFor={ids.next} hint={`至少 ${MIN_PASSWORD_LENGTH} 个字符`} label="新密码">
        <input autoComplete="new-password" id={ids.next} minLength={MIN_PASSWORD_LENGTH} maxLength={128} onChange={(event) => setNewPassword(event.target.value)} type="password" value={newPassword} />
      </SettingRow>
      <SettingRow htmlFor={ids.confirm} label="确认新密码">
        <input autoComplete="new-password" id={ids.confirm} maxLength={128} onChange={(event) => setConfirmPassword(event.target.value)} type="password" value={confirmPassword} />
      </SettingRow>
      <SaveFooter busy={busy} busyLabel="更新中" disabled={!ready} label="更新密码" status={status} />
    </ProfileSection>
  );
}
