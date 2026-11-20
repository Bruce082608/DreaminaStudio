import { Loader2 } from 'lucide-react';
import { formatUserError } from '../../utils/userErrors';

/** A status message under a form: success in green, errors in red. */
export function StatusLine({ status }) {
  if (!status) return null;
  const isError = status.tone === 'error';
  return (
    <p className={`profile-status is-${status.tone}`} role={isError ? 'alert' : 'status'}>
      {isError ? formatUserError(status.text) : status.text}
    </p>
  );
}

/** One card on the right-hand side; a form when it saves something. */
export function ProfileSection({ children, description, id, onSubmit, title }) {
  const Tag = onSubmit ? 'form' : 'section';
  return (
    <Tag
      aria-labelledby={`${id}-title`}
      className="profile-card profile-section"
      id={id}
      onSubmit={onSubmit}
    >
      <header className="profile-section-head">
        <h2 id={`${id}-title`}>{title}</h2>
        {description ? <p>{description}</p> : null}
      </header>
      {children}
    </Tag>
  );
}

/** Label (and hint) on the left, control on the right. */
export function SettingRow({ children, hint, htmlFor, label }) {
  return (
    <div className="profile-row">
      <div className="profile-row-label">
        {htmlFor ? <label htmlFor={htmlFor}>{label}</label> : <span>{label}</span>}
        {hint ? <small>{hint}</small> : null}
      </div>
      <div className="profile-row-control">{children}</div>
    </div>
  );
}

export function SaveFooter({ busy, busyLabel = '保存中', disabled, label = '保存', status }) {
  return (
    <footer className="profile-section-foot">
      <StatusLine status={status} />
      <button className="profile-primary" disabled={busy || disabled} type="submit">
        {busy ? <Loader2 className="spin" size={16} /> : null}
        {busy ? busyLabel : label}
      </button>
    </footer>
  );
}

export function Switch({ checked, disabled = false, id, label, onChange }) {
  return (
    <button
      aria-checked={checked}
      aria-label={label}
      className="profile-switch"
      disabled={disabled}
      id={id}
      onClick={() => onChange(!checked)}
      role="switch"
      type="button"
    >
      <span aria-hidden="true" />
    </button>
  );
}
