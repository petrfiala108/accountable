/** Fetch with RFC 9457 problem+json errors. */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly title: string,
    readonly detail: string,
  ) {
    super(`${title}: ${detail}`);
  }
}

export class UnreachableError extends Error {}

export async function getJSON<T>(path: string, params?: Record<string, string | undefined>) {
  const query = params
    ? "?" +
      Object.entries(params)
        .filter((e): e is [string, string] => e[1] !== undefined)
        .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`)
        .join("&")
    : "";
  let res: Response;
  try {
    res = await fetch(`/api${path}${query}`);
  } catch (err) {
    throw new UnreachableError(String(err));
  }
  if (!res.ok) {
    let title = res.statusText;
    let detail = "";
    try {
      const body = (await res.json()) as { title?: string; detail?: string };
      title = body.title ?? title;
      detail = body.detail ?? "";
    } catch {
      /* not JSON */
    }
    if (res.status >= 502 && res.status <= 504) throw new UnreachableError(title);
    throw new ApiError(res.status, title, detail);
  }
  return (await res.json()) as T;
}
