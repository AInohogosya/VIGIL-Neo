/**
 * web/proxy.ts
 *
 * Thin, typed client used by the localhost dashboard to call the VIGIL
 * HTTP API defined in src/vigil/web/server.py.
 *
 * All endpoints are localhost-only; the base URL defaults to
 * http://127.0.0.1:8787 and can be overridden through the VIGIL_DASHBOARD_URL
 * environment variable.
 *
 * Types are provided for every endpoint payload so the localhost UI can be
 * built (or type-checked) without importing anything from the Python package.
 */

export const DEFAULT_BASE_URL =
  process.env["VIGIL_DASHBOARD_URL"] ?? "http://127.0.0.1:8787";

/* ------------------------------------------------------------------ */
/*  Types                                                             */
/* ------------------------------------------------------------------ */

export interface PermissionState {
  mode: string;
  valid_modes: readonly string[];
  sandbox_overrides: Record<string, unknown>;
  description: Record<string, string>;
}

export interface StatusResponse {
  phase: string;
  busy: boolean;
  provider: string;
  model: string;
  vitals: Record<string, unknown>;
  purposes: Record<string, string>;
  ticks: number;
  loom: number;
  sleeping: boolean;
  sleep_stage: string;
  approvals: number;
  demesne: string;
  warnings: string[];
}

export interface ChatRequest {
  text: string;
}

export interface ChatResponse {
  [key: string]: unknown;
}

export interface ConfigResponse {
  yaml: string;
  data: Record<string, unknown>;
}

export interface ConfigSaveRequest {
  yaml?: string;
  data?: Record<string, unknown>;
}

export interface ConfigSaveResponse {
  ok: true;
  data: Record<string, unknown>;
}

export interface BindRequest {
  purpose: string;
  provider: string;
  model_id: string;
}

export interface BindResponse {
  [key: string]: unknown;
}

export interface ApprovalsResponse {
  pending: unknown[];
}

export interface ApprovalDecideRequest {
  decision: boolean;
}

export interface ApprovalDecideResponse {
  resolved: boolean;
}

export interface SecretsStatusResponse {
  [key: string]: unknown;
}

export interface SecretsSetRequest {
  key: string;
  value: string;
}

export interface SecretsSetResponse {
  ok: true;
  key: string;
}

export interface SetModeRequest {
  mode: string;
  overrides?: Record<string, unknown>;
}

export interface SetModeResponse {
  ok: true;
  permissions: PermissionState;
}

/* ------------------------------------------------------------------ */
/*  Error type                                                        */
/* ------------------------------------------------------------------ */

export class ApiError extends Error {
  readonly status: number;
  readonly body: unknown;

  constructor(status: number, body: unknown, message?: string) {
    super(message ?? `API error ${status}`);
    this.status = status;
    this.body = body;
  }
}

/* ------------------------------------------------------------------ */
/*  Tiny fetch wrapper                                                */
/* ------------------------------------------------------------------ */

async function http<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const baseUrl = DEFAULT_BASE_URL.replace(/\/+$/, "");
  const url = `${baseUrl}${path}`;

  const init: RequestInit = {
    method,
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
      "VIGIL-Origin": "web-ui",
    },
  };

  if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers = {
      ...(init.headers as Record<string, string>),
      "Content-Type": "application/json",
    };
  }

  const res = await fetch(url, init);

  let parsed: unknown = null;
  const contentType = res.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    parsed = await res.json();
  } else {
    parsed = await res.text();
  }

  if (!res.ok) {
    throw new ApiError(res.status, parsed, parseError(parsed));
  }

  return parsed as T;
}

function parseError(body: unknown): string {
  if (typeof body === "object" && body !== null && "error" in body) {
    const err = (body as { error: unknown }).error;
    if (typeof err === "string") return err;
    if (err instanceof Error) return err.message;
  }
  if (typeof body === "string") return body;
  return String(body);
}

/* ------------------------------------------------------------------ */
/*  Public API                                                        */
/* ------------------------------------------------------------------ */

export const api = {
  /**
   * GET /api/status
   */
  status() {
    return http<StatusResponse>("GET", "/api/status");
  },

  /**
   * POST /api/chat
   */
  chat(text: string) {
    return http<ChatResponse>("POST", "/api/chat", { text } satisfies ChatRequest);
  },

  /**
   * GET /api/config  – returns safe YAML + secrets-stripped JSON payload.
   */
  config() {
    return http<ConfigResponse>("GET", "/api/config");
  },

  /**
   * POST /api/config  – round-trip YAML or JSON dict through Python Config.
   */
  async saveConfig(body: ConfigSaveRequest) {
    return http<ConfigSaveResponse>("POST", "/api/config", body);
  },

  /**
   * GET /api/secrets
   */
  secretsStatus() {
    return http<SecretsStatusResponse>("GET", "/api/secrets");
  },

  /**
   * POST /api/secrets  – set a single secret; key follows
   * `<provider>:<field>`  convention (e.g. `openai:api_key`).
   */
  setSecret(body: SecretsSetRequest) {
    return http<SecretsSetResponse>("POST", "/api/secrets", body);
  },

  /**
   * DELETE /api/secrets/:key
   */
  deleteSecret(key: string) {
    return http<{ ok: true }>("DELETE", `/api/secrets/${encodeURIComponent(key)}`);
  },

  /**
   * GET /api/permissions  – current mode, valid modes, sandbox overrides
   * and human-readable descriptions.
   */
  permissions() {
    return http<PermissionState>("GET", "/api/permissions");
  },

  /**
   * POST /api/permissions  – change mode and apply sandbox overrides
   * atomically (best-effort; UI client may retry).
   */
  setPermissions(body: SetModeRequest) {
    return http<SetModeResponse>("POST", "/api/permissions", body);
  },

  /**
   * POST /api/bind  – propose a provider/model binding (consent required).
   */
  bind(body: BindRequest) {
    return http<BindResponse>("POST", "/api/bind", body);
  },

  /**
   * GET /api/approvals
   */
  approvals() {
    return http<ApprovalsResponse>("GET", "/api/approvals");
  },

  /**
   * POST /api/approvals/:id
   */
  decideApproval(id: string, decision: boolean) {
    return http<ApprovalDecideResponse>(
      "POST",
      `/api/approvals/${encodeURIComponent(id)}`,
      { decision } as ApprovalDecideRequest,
    );
  },

  /**
   * GET /api/transcript?limit=80
   */
  transcript(limit = 80) {
    return http<{ messages: Array<{ kind: string; text: string } }>(
      "GET",
      `/api/transcript?limit=${limit}`,
    );
  },

  /**
   * GET /api/i18n  – translations & supported language list.
   */
  i18n() {
    return http<{
      lang: string;
      labels: Record<string, string>;
      strings: Record<string, Record<string, string>>;
      supported: string[];
    }>("GET", "/api/i18n");
  },

  /**
   * GET /api/hub  – ActivityHub snapshot (phase ticks, vitals, etc.)
   */
  hub() {
    return http<Record<string, unknown>>("GET", "/api/hub");
  },
};

export default api;
