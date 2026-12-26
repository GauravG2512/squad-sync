import axios from 'axios';

export const API_BASE_URL = import.meta.env?.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/v1';

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Automatic JWT Bearer token injection
apiClient.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('squadsync_token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => Promise.reject(error)
);

export const saveTokens = ({ access_token, refresh_token }) => {
  localStorage.setItem('squadsync_token', access_token);
  if (refresh_token) localStorage.setItem('squadsync_refresh_token', refresh_token);
};

export const clearSession = () => {
  ['squadsync_token', 'squadsync_refresh_token', 'squadsync_user'].forEach((key) => localStorage.removeItem(key));
};

// Renews an expired login. Requests that fail at the same time share one renewal.
let renewal = null;
const renewLogin = () => {
  renewal ??= (async () => {
    const refreshToken = localStorage.getItem('squadsync_refresh_token');
    // The user may log out or log in again while this runs: never overwrite that
    const unchanged = () => localStorage.getItem('squadsync_refresh_token') === refreshToken;
    try {
      if (!refreshToken) return false;
      const res = await axios.post(`${API_BASE_URL}/auth/refresh`, { refresh_token: refreshToken });
      if (unchanged()) saveTokens(res.data.data);
      return !!localStorage.getItem('squadsync_token');
    } catch (err) {
      // Only a refusal ends the login; a network or server problem does not
      if (![401, 403, 422].includes(err.response?.status)) throw err;
      if (!unchanged()) return !!localStorage.getItem('squadsync_token');
      return false;
    }
  })().finally(() => {
    renewal = null;
  });
  return renewal;
};

// Response interceptor to handle ApiResponse envelopes and errors
apiClient.interceptors.response.use(
  (response) => {
    // If standard backend envelope { success: true, data: ..., message: ... }
    return response.data;
  },
  async (error) => {
    const { config } = error;
    const isLoginCall = /^\/auth\/(?!me)/.test(config?.url || '');
    if (error.response?.status === 401 && !isLoginCall && !config.retried && localStorage.getItem('squadsync_token')) {
      let renewed;
      try {
        renewed = await renewLogin();
      } catch {
        return Promise.reject(new Error('Could not reach the server. Please try again.'));
      }
      if (renewed) return apiClient({ ...config, retried: true });
      clearSession();
      window.dispatchEvent(new Event('squadsync:session-expired'));
    }
    const data = error.response?.data;
    let message = 'An unexpected network error occurred.';

    if (data?.errors?.[0]?.message) {
      message = data.errors[0].message;
    } else if (Array.isArray(data?.detail)) {
      message = data.detail
        .map((d) => (d.msg ? d.msg.replace(/^Value error,\s*/i, '') : typeof d === 'string' ? d : JSON.stringify(d)))
        .join('; ');
    } else if (typeof data?.detail === 'string') {
      message = data.detail;
    } else if (typeof data?.message === 'string') {
      message = data.message;
    } else if (error.message) {
      message = error.message;
    }

    return Promise.reject(Object.assign(new Error(message), { status: error.response?.status }));
  }
);

export const getAvatarSrc = (avatar) => {
  if (!avatar) return null;
  if (avatar.startsWith('http://') || avatar.startsWith('https://') || avatar.startsWith('data:')) {
    return avatar;
  }
  const root = API_BASE_URL.replace(/\/api\/v1\/?$/, '');
  return `${root}${avatar.startsWith('/') ? '' : '/'}${avatar}`;
};

export default apiClient;
