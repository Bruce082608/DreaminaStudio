// Segmented sub-navigation used inside long admin pages. Every section stays
// mounted (hidden with the `hidden` attribute) so unsaved form edits survive
// switching between tabs.
import { useEffect, useRef } from 'react';

export default function AdminSubTabs({ label, tabs, active, onChange }) {
  const listRef = useRef(null);
  // On phones the tabs scroll sideways; the active one is always in view.
  useEffect(() => {
    const list = listRef.current;
    const tab = list?.querySelector(`[data-tab-id="${active}"]`);
    if (!tab || list.scrollWidth <= list.clientWidth) return;
    list.scrollTo({ left: tab.offsetLeft - (list.clientWidth - tab.offsetWidth) / 2, behavior: 'smooth' });
  }, [active]);

  function handleKeyDown(event) {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const index = tabs.findIndex((tab) => tab.id === active);
    let nextIndex = index;
    if (event.key === 'ArrowLeft') nextIndex = (index - 1 + tabs.length) % tabs.length;
    if (event.key === 'ArrowRight') nextIndex = (index + 1) % tabs.length;
    if (event.key === 'Home') nextIndex = 0;
    if (event.key === 'End') nextIndex = tabs.length - 1;
    const next = tabs[nextIndex];
    onChange(next.id);
    event.currentTarget.querySelector(`[data-tab-id="${next.id}"]`)?.focus();
  }

  return (
    <div className="admin-subtabs" role="tablist" aria-label={label} onKeyDown={handleKeyDown} ref={listRef}>
      {tabs.map((tab) => {
        const Icon = tab.icon;
        const selected = tab.id === active;
        return (
          <button
            aria-controls={`admin-tabpanel-${tab.id}`}
            aria-selected={selected}
            className={selected ? 'active' : ''}
            data-tab-id={tab.id}
            id={`admin-tab-${tab.id}`}
            key={tab.id}
            onClick={() => onChange(tab.id)}
            role="tab"
            tabIndex={selected ? 0 : -1}
            type="button"
          >
            {Icon ? <Icon size={15} /> : null}
            <span>{tab.label}</span>
            {tab.badge ? <em>{tab.badge}</em> : null}
          </button>
        );
      })}
    </div>
  );
}

export function AdminTabPanel({ id, active, children, className = '' }) {
  return (
    <div
      aria-labelledby={`admin-tab-${id}`}
      className={`admin-tabpanel ${className}`.trim()}
      hidden={id !== active}
      id={`admin-tabpanel-${id}`}
      role="tabpanel"
    >
      {children}
    </div>
  );
}
