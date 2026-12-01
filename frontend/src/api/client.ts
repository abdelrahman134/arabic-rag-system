// HTTP client for the backend API (/api). Access token in memory, refresh token in
// sessionStorage (cleared when the tab closes). A 401 triggers one refresh + retry.

const REFRESH_KEY = "rag.refresh";

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: unknown,
  ) {
    super(typeof detail === "string" ? detail : `HTTP ${status}`);
  }
  /** A stable code for translation (errors.<code>), when the API sent one. */
  get code(): string {
    if (typeof this.detail === "string") return this.detail.split(":")[0] ?? "unknown";
    if (Array.isArray(this.detail)) {
      const first = this.detail[0] as unknown;
      if (typeof first === "string") return first.split(":")[0] ?? "unknown";
      return "validation";
    }
    return this.status >= 500 ? "server" : "unknown";
  }
}

let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
let onLogout: (() => void) | null = null;

function safeSession(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export const tokens = {
  set(access: string, refresh: string) {
    accessToken = access;
    safeSession()?.setItem(REFRESH_KEY, refresh);
  },
  clear() {
    accessToken = null;
    safeSession()?.removeItem(REFRESH_KEY);
  },
  refreshToken(): string | null {
    return safeSession()?.getItem(REFRESH_KEY) ?? null;
  },
  hasAccess(): boolean {
    return accessToken !== null;
  },
  onLogout(fn: () => void) {
    onLogout = fn;
  },
};

interface TokenOut {
  access_token: string;
  refresh_token: string;
}

async function refresh(): Promise<boolean> {
  const rt = tokens.refreshToken();
  if (!rt) return false;
  const r = await fetch("/api/auth/refresh", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: rt }),
  });
  if (!r.ok) {
    tokens.clear();
    return false;
  }
  const t = (await r.json()) as TokenOut;
  tokens.set(t.access_token, t.refresh_token);
  return true;
}

/** Refresh once even when several requests hit 401 together. */
export function ensureFresh(): Promise<boolean> {
  refreshing ??= refresh().finally(() => {
    refreshing = null;
  });
  return refreshing;
}

export interface RequestOptions {
  method?: string;
  json?: unknown;
  form?: FormData;
  signal?: AbortSignal;
}

async function raw(path: string, opts: RequestOptions, retry = true): Promise<Response> {
  const headers: Record<string, string> = {};
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  let body: BodyInit | undefined;
  if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.json);
  } else if (opts.form) {
    body = opts.form;
  }
  const r = await fetch(`/api${path}`, {
    method: opts.method ?? (body ? "POST" : "GET"),
    headers,
    body,
    signal: opts.signal,
  });
  if (r.status === 401 && retry && tokens.refreshToken()) {
    if (await ensureFresh()) return raw(path, opts, false);
    onLogout?.();
  }
  if (!r.ok) {
    let detail: unknown = r.statusText;
    try {
      detail = ((await r.json()) as { detail?: unknown }).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(r.status, detail);
  }
  return r;
}

export async function api<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const r = await raw(path, opts);
  if (r.status === 204) return undefined as T;
  return (await r.json()) as T;
}

/** Object URL for an authenticated binary (page images); caller revokes it. */
export async function blobUrl(path: string): Promise<string> {
  const r = await raw(path, {});
  return URL.createObjectURL(await r.blob());
}

/** Save an authenticated file (original document). */
export async function download(path: string, fileName: string): Promise<void> {
  const url = await blobUrl(path);
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export interface SseEvent {
  event: string;
  data: Record<string, unknown>;
}

/** Parse a text/event-stream body into events. */
export function parseSse(buffer: string): { events: SseEvent[]; rest: string } {
  const events: SseEvent[] = [];
  const blocks = buffer.split("\n\n");
  const rest = blocks.pop() ?? "";
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    try {
      events.push({ event, data: JSON.parse(data.join("\n") || "{}") as Record<string, unknown> });
    } catch {
      events.push({ event, data: {} });
    }
  }
  return { events, rest };
}

/** POST a question and deliver server-sent events as they arrive. */
export async function streamChat(
  body: { question: string; conversation_id?: string },
  onEvent: (e: SseEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const r = await raw("/chat", { json: body, signal });
  const reader = r.body?.getReader();
  if (!reader) throw new ApiError(500, "no_stream");
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const { events, rest } = parseSse(buffer);
    buffer = rest;
    events.forEach(onEvent);
  }
  if (buffer.trim()) parseSse(buffer + "\n\n").events.forEach(onEvent);
}
