export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '');

function formatApiErrorDetail(detail, status) {
  if (typeof detail === 'string' && detail.trim()) {
    return detail;
  }

  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (typeof item === 'string') return item;
        if (!item || typeof item !== 'object') return null;
        const field = Array.isArray(item.loc) ? item.loc.at(-1) : null;
        return [field, item.msg].filter(Boolean).join(': ');
      })
      .filter(Boolean);
    if (messages.length) return messages.join('; ');
  }

  if (detail && typeof detail === 'object') {
    return detail.message || detail.error || `API request failed: ${status}`;
  }

  return `API request failed: ${status}`;
}

async function fetchApiResponse(path, options = {}) {
  const { authToken, ...fetchOptions } = options;
  const isFormData = fetchOptions.body instanceof FormData;
  const headers = {
    ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
    ...fetchOptions.headers,
  };

  if (authToken) {
    headers.Authorization = `Bearer ${authToken}`;
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...fetchOptions,
    headers,
  });

  if (!response.ok) {
    const errorBody = await response.json().catch(() => null);
    const error = new Error(formatApiErrorDetail(errorBody?.detail, response.status));
    error.status = response.status;
    throw error;
  }

  return response;
}

export async function apiRequest(path, options = {}) {
  const response = await fetchApiResponse(path, options);

  if (response.status === 204) return null;
  return response.json();
}

export async function apiBlobRequest(path, options = {}) {
  const response = await fetchApiResponse(path, options);
  return response.blob();
}
