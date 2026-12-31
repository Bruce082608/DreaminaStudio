import { backendKey } from './desktopSession';

// A phone may reload the tab while the user is checking their inbox.
// Keep only the association needed by the API, never the code or a password.
const KEY = 'dreamina_studio_email_challenge';

export function readEmailChallenge(purpose) {
  try {
    const value = JSON.parse(window.sessionStorage.getItem(backendKey(KEY)));
    if (value?.purpose === purpose && typeof value.email === 'string' && value.email
      && typeof value.challengeId === 'string' && value.challengeId
      && Number.isFinite(value.expiresAt) && value.expiresAt > Date.now()
      && Number.isFinite(value.retryAt)) return value;
  } catch { /* This tab may have storage disabled. */ }
  return null;
}

export function saveEmailChallenge(challenge) {
  try {
    if (!challenge?.challengeId) {
      window.sessionStorage.removeItem(backendKey(KEY));
      return;
    }
    const { purpose, email, challengeId, expiresAt, retryAt } = challenge;
    window.sessionStorage.setItem(backendKey(KEY), JSON.stringify({ purpose, email, challengeId, expiresAt, retryAt }));
  } catch { /* The current form can still finish verification. */ }
}

export function codeSentMessage(purpose, seconds, message) {
  const duration = seconds % 60 === 0 ? `${seconds / 60} 分钟` : `${seconds} 秒`;
  const notice = purpose === 'register'
    ? '若邮箱可用于注册，验证码已发送'
    : (message || '如果该邮箱已注册并通过验证，请查收重置验证码');
  return `${notice}。请在 ${duration} 内完成验证。`;
}
