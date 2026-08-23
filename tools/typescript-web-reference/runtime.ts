/**
 * web/runtime.ts
 *
 * TypeScript counterpart of the VIGIL web/runtime.py WebRuntime.
 *
 * Responsibilities
 * ---------------
 * - Assemble a local VIGIL core runtime and expose an operator API
 *   the localhost dashboard can call over HTTP/WS.
 * - Provide endpoints for:
 *     • status / chat / approvals / transcript
 *     • provider & model bindings (with consent: web channel)
 *     • live model listing per provider (via OpenAI-compatible /models)
 *     • configuration (read + write through Config)
 *     • secrets management (read presence, write, delete)
 *     • SET /api/permissions (mode + sandbox overrides)
 *     • POST /api/bind (model binding proposal)
 *     • POST /api/config (YAML round-trip through Config)
 *
 * This module intentionally avoids any third-party web framework; the
 * surface is critical-subsystem sized and localhost-only.
 */

import type { IncomingMessage, ServerResponse } from "node:http";

/* ------------------------------------------------------------------- */
/*  Types                                                              */
/* ------------------------------------------------------------------- */

export interface PermissionState {
  mode: string;
  valid_modes: string[];
  sandbox_overrides: Record<string, unknown>;
  description: Record<string, string>;
}

export interface Approval {
  approved: boolean;
  channel: string;
  by: string;
}

export interface RuntimeConfig {
  permission_mode: string;
  permission_overrides: {
    sandbox: Record<string, unknown>;
  };
  [key: string]: unknown;
}

/* ------------------------------------------------------------------- */
/*  Helpers                                                            */
/* ------------------------------------------------------------------- */

function json(res: ServerResponse, status: number, body: unknown): void {
  const payload = JSON.stringify(body);
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    "Content-Length": Buffer.byteLength(payload),
  });
  res.end(payload);
}

function readJson(req: IncomingMessage): Promise<Record<string, unknown>> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    req.on("data", (chunk: Buffer) => chunks.push(chunk));
    req.on("end", () => {
      try {
        const raw = Buffer.concat(chunks).toString("utf-8");
        resolve(raw ? (JSON.parse(raw) as Record<string, unknown>) : {});
      } catch (err) {
        reject(err instanceof Error ? err : new Error(String(err)));
      }
    });
    req.on("error", reject);
  });
}
