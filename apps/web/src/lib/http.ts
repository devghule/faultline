export class HttpError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "HttpError";
  }
}

interface RequestOptions {
  timeoutMs?: number;
}

async function request<T>(
  method: "GET" | "POST",
  path: string,
  opts: RequestOptions,
  body?: unknown,
): Promise<T> {
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: {
      Accept: "application/json",
      // State-changing calls must carry this; the API rejects them otherwise (CSRF).
      ...(method === "POST" ? { "X-Requested-With": "faultline" } : {}),
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    signal: AbortSignal.timeout(opts.timeoutMs ?? 8000),
  });
  if (!response.ok) {
    throw new HttpError(
      response.status,
      `${method} ${path} failed with ${String(response.status)}`,
    );
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** Typed JSON GET with a timeout. All API reads go through here. */
export function getJson<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  return request<T>("GET", path, opts);
}

export function postJson<T>(path: string, body?: unknown, opts: RequestOptions = {}): Promise<T> {
  return request<T>("POST", path, opts, body);
}

export function isUnauthorized(error: unknown): boolean {
  return error instanceof HttpError && error.status === 401;
}
