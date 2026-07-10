export const HOME_ROUTE = '#/';
export const CREATE_ROUTE = '#/create';
export const LOGIN_ROUTE = '#/login';
export const REGISTER_ROUTE = '#/register';
export const ADMIN_ROUTE = '#/admin';

const routeMap = {
  [CREATE_ROUTE]: 'create',
  [LOGIN_ROUTE]: 'login',
  [REGISTER_ROUTE]: 'register',
  [ADMIN_ROUTE]: 'admin',
};

export function getPageFromHash() {
  if (typeof window === 'undefined') return 'home';
  return routeMap[window.location.hash] || 'home';
}

export function goTo(route) {
  window.location.hash = route;
  window.requestAnimationFrame(() => window.scrollTo({ top: 0, left: 0 }));
}
