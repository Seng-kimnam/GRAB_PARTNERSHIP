export const DEFAULT_UPSTREAM_API_URL = "https://api.event-partner.workers.dev/api/v1";
export const API_PROXY_PREFIX = "/api/v1";

const FORWARDED_REQUEST_HEADERS = ["authorization", "content-type", "accept"] as const;
const FORWARDED_RESPONSE_HEADERS = [
  "content-type",
  "content-disposition",
  "cache-control",
  "retry-after",
] as const;
const BODY_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
const NULL_BODY_STATUSES = new Set([204, 205, 304]);

/** Resolve the upstream backend base URL for server-side requests and proxying. */
export function getUpstreamApiUrl(env: Record<string, string | undefined> = process.env): string {
  const raw = (env.API_URL ?? env.NEXT_PUBLIC_API_URL ?? "").trim();
  if (/^https?:\/\//i.test(raw)) {
    return raw.replace(/\/+$/, "");
  }
  return DEFAULT_UPSTREAM_API_URL;
}

/** Browser calls stay same-origin via /api/v1 so cross-origin CORS never blocks them. */
export function buildApiUrl(
  path: string,
  isBrowser = typeof window !== "undefined",
  env: Record<string, string | undefined> = process.env,
): string {
  const normalized = path.startsWith("/") ? path : `/${path}`;
  return isBrowser ? `${API_PROXY_PREFIX}${normalized}` : `${getUpstreamApiUrl(env)}${normalized}`;
}

/** Build and validate the upstream URL for a proxied /api/v1/[...path] request. */
export function buildUpstreamUrl(
  segments: string[],
  search = "",
  baseUrl = getUpstreamApiUrl(),
): string {
  if (segments.length === 0) {
    throw new Error("Missing API path");
  }
  for (const segment of segments) {
    if (!segment || segment === "." || segment === ".." || segment.includes("/") || segment.includes("\\")) {
      throw new Error("Invalid API path segment");
    }
  }

  const base = new URL(`${baseUrl.replace(/\/+$/, "")}/`);
  const encodedPath = segments.map((segment) => encodeURIComponent(segment)).join("/");
  const target = new URL(encodedPath, base);
  if (target.origin !== base.origin || !target.pathname.startsWith(base.pathname)) {
    throw new Error("Invalid API path");
  }
  target.search = search;
  return target.toString();
}

/** Forward a same-origin /api/v1 request to the backend API on the server side. */
export async function proxyApiRequest(
  request: Request,
  segments: string[],
  search: string,
  fetchImpl: typeof fetch = fetch,
  env: Record<string, string | undefined> = process.env,
): Promise<Response> {
  let targetUrl: string;
  try {
    targetUrl = buildUpstreamUrl(segments, search, getUpstreamApiUrl(env));
  } catch {
    return Response.json({ detail: "invalid_path" }, { status: 400 });
  }

  const headers = new Headers();
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }

  let body: ArrayBuffer | undefined;
  if (BODY_METHODS.has(request.method.toUpperCase())) {
    const buffer = await request.arrayBuffer();
    if (buffer.byteLength > 0) body = buffer;
  }

  let upstream: Response;
  try {
    upstream = await fetchImpl(targetUrl, {
      method: request.method,
      headers,
      body,
      cache: "no-store",
    });
  } catch {
    return Response.json({ detail: "upstream_unreachable" }, { status: 502 });
  }

  const responseHeaders = new Headers();
  for (const name of FORWARDED_RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) responseHeaders.set(name, value);
  }

  return new Response(NULL_BODY_STATUSES.has(upstream.status) ? null : upstream.body, {
    status: upstream.status,
    headers: responseHeaders,
  });
}
