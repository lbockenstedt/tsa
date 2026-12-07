/** Thin fetch wrapper. Credentials included so the session cookie is sent. */
export async function api<T = unknown>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers ?? {}),
    },
    credentials: 'include',
  });

  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body?.error) message = body.error;
    } catch {
      // ignore non-JSON error bodies
    }
    throw new Error(message);
  }

  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** Perform an authenticated HTTP GET request against the API. */
export const apiGet = <T = unknown>(path: string) => api<T>(path);

/** Perform an authenticated HTTP POST request with JSON payload. */
export const apiPost = <T = unknown>(path: string, body?: unknown) =>
  api<T>(path, { method: 'POST', body: body !== undefined ? JSON.stringify(body) : undefined });

/** Perform an authenticated HTTP PATCH request with JSON payload. */
export const apiPatch = <T = unknown>(path: string, body?: unknown) =>
  api<T>(path, { method: 'PATCH', body: body !== undefined ? JSON.stringify(body) : undefined });

/** Perform an authenticated HTTP DELETE request against the API. */
export const apiDelete = <T = unknown>(path: string) => api<T>(path, { method: 'DELETE' });
