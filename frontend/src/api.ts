export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export type AuthenticatedUser = {
  id: string;
  business_id: string;
  email: string;
  full_name: string;
  role: string;
};

export type AuthResponse = {
  user: AuthenticatedUser;
  csrf_token: string;
};

export class ApiError extends Error {
  constructor(readonly status: number, message = "The request could not be completed.") {
    super(message);
    this.name = "ApiError";
  }
}

type ApiRequestOptions = {
  csrfToken?: string;
  onUnauthorized?: () => void;
};

export async function apiRequest(
  path: string,
  init: RequestInit = {},
  options: ApiRequestOptions = {},
): Promise<Response> {
  const headers = new Headers(init.headers);
  if (options.csrfToken) headers.set("X-CSRF-Token", options.csrfToken);

  const url = /^https?:\/\//i.test(path) ? path : `${API_BASE_URL}${path}`;
  const response = await fetch(url, {
    ...init,
    headers,
    credentials: "include",
  });

  if (response.status === 401) options.onUnauthorized?.();
  return response;
}

export async function responseJson<T>(response: Response): Promise<T> {
  if (!response.ok) throw new ApiError(response.status);
  if (response.status === 204) return undefined as T;

  const contentType = response.headers.get("content-type") ?? "";
  if (!/application\/(?:[\w.+-]*\+)?json\b/i.test(contentType)) {
    throw new ApiError(response.status, "The server returned an unexpected response.");
  }

  return (await response.json()) as T;
}
