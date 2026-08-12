import { frontendEnvConfig } from "@portfolio/shared-config";
import type { AdminLoginRequest, AdminSessionResponse } from "@portfolio/shared-contracts";

export const ADMIN_AUTH_EXPIRED_EVENT = "portfolio-admin-auth-expired";

let currentAdminCsrfToken: string | null = null;

export class AdminUnauthorizedError extends Error {
  public constructor(message = "Administrative session is missing or expired.") {
    super(message);
    this.name = "AdminUnauthorizedError";
  }
}

export class AdminApiRequestError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly traceId: string | null;
  public readonly details: Record<string, unknown>;

  public constructor(options: {
    status: number;
    code: string;
    message: string;
    traceId: string | null;
    details: Record<string, unknown>;
  }) {
    const diagnosticSuffix = options.traceId
      ? `${options.code}; traceId: ${options.traceId}`
      : options.code;
    super(`${options.message} (${diagnosticSuffix})`);
    this.name = "AdminApiRequestError";
    this.status = options.status;
    this.code = options.code;
    this.traceId = options.traceId;
    this.details = options.details;
  }
}

interface ApiErrorPayload {
  code?: unknown;
  message?: unknown;
  detail?: unknown;
  details?: unknown;
  traceId?: unknown;
}

async function buildAdminApiRequestError(response: Response): Promise<AdminApiRequestError> {
  let payload: ApiErrorPayload = {};
  try {
    const parsedPayload: unknown = await response.json();
    if (parsedPayload && typeof parsedPayload === "object" && !Array.isArray(parsedPayload)) {
      payload = parsedPayload as ApiErrorPayload;
    }
  } catch {
    // Empty and non-JSON error responses still receive a stable client-side fallback.
  }

  const code = typeof payload.code === "string" && payload.code.length > 0
    ? payload.code
    : `HTTP_${response.status}`;
  const message = typeof payload.message === "string" && payload.message.length > 0
    ? payload.message
    : typeof payload.detail === "string" && payload.detail.length > 0
      ? payload.detail
      : "Administrative API request failed.";
  const traceId = typeof payload.traceId === "string" && payload.traceId.length > 0
    ? payload.traceId
    : null;
  const details = payload.details && typeof payload.details === "object" && !Array.isArray(payload.details)
    ? payload.details as Record<string, unknown>
    : {};

  return new AdminApiRequestError({ status: response.status, code, message, traceId, details });
}

export function setAdminCsrfToken(nextCsrfToken: string | null): void {
  currentAdminCsrfToken = nextCsrfToken;
}

export async function requestAdminJson<TResponse>(
  pathname: string,
  init: RequestInit,
  signal?: AbortSignal,
): Promise<TResponse> {
  const headers = new Headers(init.headers ?? {});
  headers.set("Accept", "application/json");

  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  if (
    currentAdminCsrfToken &&
    init.method &&
    !["GET", "HEAD", "OPTIONS"].includes(init.method.toUpperCase())
  ) {
    headers.set("X-CSRF-Token", currentAdminCsrfToken);
  }

  const response = await fetch(pathname, {
    ...init,
    credentials: "include",
    headers,
    signal,
  });

  if (response.status === 401) {
    currentAdminCsrfToken = null;
    window.dispatchEvent(new CustomEvent(ADMIN_AUTH_EXPIRED_EVENT));
    throw new AdminUnauthorizedError();
  }

  if (!response.ok) {
    throw await buildAdminApiRequestError(response);
  }

  if (response.status === 204) {
    return undefined as TResponse;
  }

  return (await response.json()) as TResponse;
}

export async function fetchCurrentAdminSession(signal?: AbortSignal): Promise<AdminSessionResponse> {
  const sessionResponse = await requestAdminJson<AdminSessionResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/auth/session`,
    { method: "GET" },
    signal,
  );
  currentAdminCsrfToken = sessionResponse.csrfToken;
  return sessionResponse;
}

export async function loginToAdminPanel(
  requestPayload: AdminLoginRequest,
): Promise<AdminSessionResponse> {
  const sessionResponse = await requestAdminJson<AdminSessionResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/auth/session`,
    {
      method: "POST",
      body: JSON.stringify(requestPayload),
    },
  );
  currentAdminCsrfToken = sessionResponse.csrfToken;
  return sessionResponse;
}

export async function logoutFromAdminPanel(): Promise<void> {
  await requestAdminJson<void>(`${frontendEnvConfig.adminApiBaseUrl}/auth/session`, {
    method: "DELETE",
  });
  currentAdminCsrfToken = null;
}
