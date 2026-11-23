// Phone layout: which bottom tab the workspace opens on.
//
// The workspace owns its tabs (创作 / 任务 / AI 导演). Other pages that show
// the bottom bar (个人中心, 积分中心) leave a one-shot request here before
// navigating back, and the workspace takes it on mount.

/** Keep in sync with the 720px phone breakpoint in workspace.css / mobile.css. */
export const PHONE_QUERY = '(max-width: 720px)';

const VIEW_REQUEST_KEY = 'dreamina_studio_mobile_view';
const VIEWS = new Set(['create', 'tasks', 'agent']);

export function requestMobileView(view) {
  if (!VIEWS.has(view)) return;
  try {
    window.sessionStorage.setItem(VIEW_REQUEST_KEY, view);
  } catch {
    // The workspace opens on 创作 instead.
  }
}

/** The requested tab, removed once read; '' when none was left. */
export function takeMobileViewRequest() {
  try {
    const view = window.sessionStorage.getItem(VIEW_REQUEST_KEY) || '';
    window.sessionStorage.removeItem(VIEW_REQUEST_KEY);
    return VIEWS.has(view) ? view : '';
  } catch {
    return '';
  }
}
