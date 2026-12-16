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

export interface LlmStatus {
  connected: boolean;
  model: string;
  model_available: boolean | null;
  error_code: string | null;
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

export type RagMode = "hybrid" | "lexical" | "semantic";

export interface Citation {
  marker: string;
  resource_id: string;
  chunk_id: string;
  thread_id: string | null;
  subject: string | null;
  sender: string | null;
  sent_at: string | null;
  quoted_text: string | null;
}

export interface AnswerResponse {
  request_id: string;
  retrieval_request_id: string;
  answer: string;
  citations: Citation[];
  insufficient_evidence: boolean;
  warnings: string[];
  model: string | null;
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
