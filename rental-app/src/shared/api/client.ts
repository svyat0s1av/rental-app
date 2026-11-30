import axios from 'axios';
import type { InternalAxiosRequestConfig } from 'axios';

export const BACKEND_URL =
  import.meta.env.VITE_BACKEND_URL ||
  `http://${window.location.hostname}:8000`;

const api = axios.create({
  baseURL: `${BACKEND_URL}/api`,
});

const authApi = axios.create({
  baseURL: `${BACKEND_URL}/api`,
  withCredentials: true,
});

type RetryConfig = InternalAxiosRequestConfig & {
  _retry?: boolean;
  _session?: string | null;
};

let refreshPromise: Promise<string> | null = null;
let loggingOut = false;
let authQueue: Promise<unknown> = Promise.resolve();


function withAuthLock<T>(
  action: () => Promise<T>
): Promise<T> {
  if (navigator.locks) {
    return navigator.locks.request('rental-app-auth', action);
  }

  const result = authQueue.then(action);
  authQueue = result.catch(() => undefined);

  return result;
}


export async function login(formData: URLSearchParams) {
  await withAuthLock(async () => {
    const { data } = await authApi.post(
      '/auth/login',
      formData
    );

    localStorage.setItem(
      'auth_session',
      Array.from(
        crypto.getRandomValues(new Uint32Array(4))
      ).join('-')
    );

    localStorage.setItem('token', data.access_token);
  });
}


export async function logout() {
  loggingOut = true;

  try {
    await withAuthLock(async () => {
      await authApi.post('/auth/logout');

      localStorage.removeItem('token');
      localStorage.removeItem('auth_session');
    });
  } finally {
    loggingOut = false;
  }
}


function refreshAccessToken(
  failedToken: string,
  session: string | null
): Promise<string> {

  if (!refreshPromise) {
    refreshPromise = withAuthLock(async () => {
      const currentToken = localStorage.getItem('token');

      if (
        loggingOut ||
        !currentToken ||
        localStorage.getItem('auth_session') !== session
      ) {
        throw new Error('Сессия завершена');
      }

      if (currentToken !== failedToken) {
        return currentToken;
      }

      try {
        const { data } = await authApi.post('/auth/refresh');

        if (
          localStorage.getItem('token') !== currentToken ||
          localStorage.getItem('auth_session') !== session
        ) {
          throw new Error('Сессия изменилась');
        }

        localStorage.setItem('token', data.access_token);

        return data.access_token;

      } catch (error) {
        if (
          axios.isAxiosError(error) &&
          error.response?.status === 401 &&
          localStorage.getItem('token') === currentToken
        ) {
          localStorage.removeItem('token');
          localStorage.removeItem('auth_session');

          window.location.assign('/login');
        }

        throw error;
      }
    }).finally(() => {
      refreshPromise = null;
    });
  }

  return refreshPromise;
}


api.interceptors.request.use((config) => {
  const retry = config as RetryConfig;

  if (
    retry._retry &&
    retry._session !== localStorage.getItem('auth_session')
  ) {
    throw new Error('Сессия изменилась');
  }

  const token = localStorage.getItem('token');

  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }

  retry._session = localStorage.getItem('auth_session');

  return config;
});


// Обновляем access token при ошибке 401
api.interceptors.response.use(
  (response) => response,

  async (error: unknown) => {
    if (!axios.isAxiosError(error)) {
      throw error;
    }

    const originalRequest = error.config as
      RetryConfig | undefined;

    if (
      error.response?.status !== 401 ||
      !originalRequest ||
      originalRequest._retry ||
      loggingOut ||
      originalRequest.url?.startsWith('/auth/')
    ) {
      throw error;
    }

    const authorization =
      originalRequest.headers.get('Authorization');

    if (
      typeof authorization !== 'string' ||
      !authorization.startsWith('Bearer ')
    ) {
      throw error;
    }

    originalRequest._retry = true;

    const session = originalRequest._session ?? null;

    if (session !== localStorage.getItem('auth_session')) {
      throw error;
    }

    const newToken = await refreshAccessToken(
      authorization.slice(7),
      session
    );

    if (
      loggingOut ||
      session !== localStorage.getItem('auth_session')
    ) {
      throw error;
    }

    originalRequest.headers.Authorization =
      `Bearer ${newToken}`;

    return api(originalRequest);
  }
);

export default api;