export class HttpError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "HttpError";
  }
}

const API_BASE = "/api";

/** Typed JSON GET with a timeout. All API calls go through here. */
export async function getJson<T>(path: string, { timeoutMs = 5000 } = {}): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { Accept: "application/json" },
    signal: AbortSignal.timeout(timeoutMs),
  });
  if (!response.ok) {
    throw new HttpError(response.status, `GET ${path} failed with ${String(response.status)}`);
  }
  return (await response.json()) as T;
}
