export class HttpError extends Error {
  constructor(
    readonly status: number,
    readonly body: unknown,
    message: string,
  ) {
    super(message);
    this.name = "HttpError";
  }
}

export class UpstreamUnavailableError extends Error {
  constructor(
    readonly url: string,
    override readonly cause: unknown,
  ) {
    super(`upstream unavailable: ${url}`);
    this.name = "UpstreamUnavailableError";
  }
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  body?: unknown;
  headers?: Record<string, string>;
  /** Per-attempt timeout. */
  timeoutMs?: number;
  /** Extra attempts after the first. Only safe for idempotent calls (GET, or POST with an idempotency key). */
  retries?: number;
  baseDelayMs?: number;
}

const RETRYABLE_STATUS = new Set([429, 502, 503, 504]);

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Exponential backoff with full jitter: random(0, base * 2^attempt). */
export function backoffDelay(attempt: number, baseDelayMs: number, random = Math.random): number {
  return Math.floor(random() * baseDelayMs * 2 ** attempt);
}

/**
 * JSON over fetch with a timeout per attempt and retries on network errors, timeouts and
 * 429/502/503/504. Trace context is propagated automatically by the OTel undici instrumentation.
 */
export async function requestJson<T>(url: string, opts: RequestOptions = {}): Promise<T> {
  const {
    method = "GET",
    body,
    headers = {},
    timeoutMs = 2000,
    retries = 0,
    baseDelayMs = 100,
  } = opts;
  let lastError: unknown;

  for (let attempt = 0; attempt <= retries; attempt++) {
    if (attempt > 0) await sleep(backoffDelay(attempt, baseDelayMs));
    let response: Response;
    try {
      response = await fetch(url, {
        method,
        headers: {
          Accept: "application/json",
          ...(body === undefined ? {} : { "Content-Type": "application/json" }),
          ...headers,
        },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        signal: AbortSignal.timeout(timeoutMs),
      });
    } catch (err) {
      lastError = err;
      continue; // network error or timeout: retry
    }

    const text = await response.text();
    const parsed: unknown = text ? safeJson(text) : undefined;
    if (response.ok) return parsed as T;
    if (RETRYABLE_STATUS.has(response.status) && attempt < retries) {
      lastError = new HttpError(
        response.status,
        parsed,
        `${method} ${url} -> ${String(response.status)}`,
      );
      continue;
    }
    throw new HttpError(response.status, parsed, `${method} ${url} -> ${String(response.status)}`);
  }

  if (lastError instanceof HttpError) throw lastError;
  throw new UpstreamUnavailableError(url, lastError);
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
}
