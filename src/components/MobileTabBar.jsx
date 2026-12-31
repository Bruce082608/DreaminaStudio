import { requestMobileView } from '../utils/mobileNav';
import { triggerNativeHaptic } from '../utils/nativeBridge';
import {
  StudioCreateIcon,
  StudioDirectorIcon,
  StudioProfileIcon,
  StudioTasksIcon,
} from './StudioIcons';
import '../styles/mobile.css';

const TABS = [
  { id: 'create', label: '创作', icon: StudioCreateIcon },
  { id: 'tasks', label: '任务', icon: StudioTasksIcon },
  { id: 'agent', label: 'AI 导演', icon: StudioDirectorIcon },
  { id: 'me', label: '我的', icon: StudioProfileIcon },
];

/**
 * The bar on pages outside the workspace (个人中心, 积分中心): 我的 is active;
 * the workspace tabs navigate back and open the chosen tab there.
 */
export function PageMobileTabBar({ active = 'me', onShowCreate, onShowMe }) {
  return (
    <MobileTabBar
      active={active}
      onSelect={(tab) => {
        if (tab === 'me') {
          onShowMe();
          return;
        }
        requestMobileView(tab);
        onShowCreate();
      }}
    />
  );
}

/**
 * Phone-only bottom navigation. ``taskCount`` badges the 任务 tab with the
 * number of runs still queued or generating.
 */
export default function MobileTabBar({ active, taskCount = 0, onSelect, onPreloadAgent }) {
  const activeIndex = TABS.findIndex(({ id }) => id === active);
  return (
    <nav className="mobile-tabbar" aria-label="主导航" style={activeIndex >= 0 ? { '--tab-index': activeIndex } : undefined}>
      {TABS.map(({ id, label, icon: Icon }) => {
        const selected = active === id;
        const badge = id === 'tasks' && taskCount > 0 ? taskCount : 0;
        return (
          <button
            aria-current={selected ? 'page' : undefined}
            aria-label={badge ? `${label}，${badge} 个进行中` : label}
            className={`mobile-tab ${selected ? 'active' : ''}`}
            key={id}
            onClick={() => {
              if (!selected) void triggerNativeHaptic('light');
              onSelect(id);
            }}
            onPointerDown={id === 'agent' ? onPreloadAgent : undefined}
            type="button"
          >
            <span className="mobile-tab-icon">
              <Icon size={22} aria-hidden="true" />
              {badge ? <span className="mobile-tab-badge" aria-hidden="true">{badge > 99 ? '99+' : badge}</span> : null}
            </span>
            <span className="mobile-tab-label">{label}</span>
          </button>
        );
      })}
    </nav>
  );
}
