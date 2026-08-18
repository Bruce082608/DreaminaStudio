export const HOME_ROUTE = '#/';
export const CREATE_ROUTE = '#/create';
export const LOGIN_ROUTE = '#/login';
export const REGISTER_ROUTE = '#/register';
export const ADMIN_ROUTE = '#/admin';
export const CREDITS_ROUTE = '#/credits';

export type PageName =
  | 'home'
  | 'create'
  | 'login'
  | 'register'
  | 'admin'
  | 'credits';

const routeMap: Record<string, PageName> = {
  [CREATE_ROUTE]: 'create',
  [LOGIN_ROUTE]: 'login',
  [REGISTER_ROUTE]: 'register',
  [ADMIN_ROUTE]: 'admin',
  [CREDITS_ROUTE]: 'credits',
};

export function getPageFromHash(): PageName {
  if (typeof window === 'undefined') return 'home';
  return routeMap[window.location.hash] || 'home';
}

export function goTo(route: string): void {
  window.location.hash = route;
  window.requestAnimationFrame(() => window.scrollTo({ top: 0, left: 0 }));
}
