export interface TokenSource {
  token?: string;
  updateToken(minValidity: number): Promise<boolean>;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export class SessionExpiredError extends Error {
  constructor() {
    super("session expired");
    this.name = "SessionExpiredError";
  }
}

export interface PortalConfig {
  keycloak_url: string;
  keycloak_realm: string;
  client_id: string;
  bulwark_url?: string;
  mcp_url?: string;
}

export interface OnboardingStatus {
  mail_address: string | null;
  status: string;
  ready: boolean;
  retry_after_seconds?: number;
  bulwark_url?: string;
  failure_code?: string;
  failure_message?: string;
}

export interface ConnectorGrant {
  connection_id: string;
  oauth_client_id: string;
  client_display_name: string | null;
  granted_scopes: string[];
  status: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  revocation_reason: string | null;
}

export interface IngestionStatus {
  mail_address: string | null;
  mail_status: string;
  mail_ready: boolean;
  preparation_status: string;
  sync_status: string;
}

export interface MailServerStatus {
  mail_address: string | null;
  environment_status: string;
  runtime_status: string;
  healthy: boolean;
  restarting: boolean;
  detail: string | null;
  error_code?: string | null;
  error_message?: string | null;
}

export interface IngestionCounts {
  emails_captured: number;
  contents_extracted: number;
  resources_indexed: number;
  chunks_indexed: number;
}

function errorDetail(body: unknown): string {
  if (typeof body === "object" && body !== null && "detail" in body) {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail) {
      return detail;
    }
  }
  return "The request could not be completed.";
}

export async function apiFetch<T>(
  auth: TokenSource,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  if (!auth.token) {
    throw new SessionExpiredError();
  }
  try {
    await auth.updateToken(30);
  } catch {
    throw new SessionExpiredError();
  }
  const token = auth.token;
  if (!token) {
    throw new SessionExpiredError();
  }
  const response = await fetch(path, {
    ...init,
    headers: {
      ...(init.headers ?? {}),
      Authorization: `Bearer ${token}`,
    },
  });
  if (response.status === 401) {
    throw new SessionExpiredError();
  }
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(errorDetail(body), response.status);
  }
  return body as T;
}
