import { NextRequest, NextResponse } from "next/server";
import { readFileSync, statSync } from "fs";

export const maxDuration = 120;

// Dokploy env tab provides BACKEND_API_URL; older local setups used
// BACKEND_API_BASE_URL. In compose the backend is the `backend` service,
// never 127.0.0.1 inside the web container.
const backendBaseUrl =
  process.env.BACKEND_API_BASE_URL ||
  process.env.BACKEND_API_URL ||
  (process.env.NODE_ENV === "production" ? "http://backend:8000" : "http://127.0.0.1:8000");

// Real secrets arrive as a bind-mounted file (host env_file paths are not
// visible to Dokploy's compose runner). CHANGE_ME placeholders in the env
// tab are treated as unset so the mounted value wins.
function secretFileValue(key: string): string {
  try {
    const text = readFileSync("/run/secrets/repo-intelligence.env", "utf8");
    for (const line of text.split("\n")) {
      const eq = line.indexOf("=");
      if (eq > 0 && line.slice(0, eq).trim() === key) return line.slice(eq + 1).trim();
    }
  } catch { /* no mounted secret file (local dev) */ }
  return "";
}

// Resolve per request (mtime-cached): the deployed web container runs as
// the unprivileged `nextjs` user while the secret file is 0600, so a
// module-load read can silently miss it and fall back to the placeholder.
// Re-reading lets a permission fix or key rotation apply without restart,
// and the warning makes the failure visible instead of a bare 401.
let cachedKey = "";
let cachedMtimeMs = -1;
let warnedUnreadable = false;
function backendApiKey(): string {
  const envKey = process.env.BACKEND_API_KEY || "";
  if (envKey && !envKey.includes("CHANGE_ME")) return envKey;
  try {
    const mtimeMs = statSync("/run/secrets/repo-intelligence.env").mtimeMs;
    if (mtimeMs !== cachedMtimeMs) {
      cachedKey = secretFileValue("BACKEND_API_KEY");
      cachedMtimeMs = mtimeMs;
    }
  } catch {
    if (!warnedUnreadable) {
      warnedUnreadable = true;
      console.warn("proxy: secret file /run/secrets/repo-intelligence.env unreadable; BACKEND_API_KEY unavailable");
    }
    cachedKey = "";
    cachedMtimeMs = -1;
  }
  return cachedKey || envKey;
}

async function proxy(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const params = await context.params;
  const path = params.path.join("/");
  const origin = request.headers.get("origin");
  if (!["GET", "HEAD", "OPTIONS"].includes(request.method) && origin) {
    try {
      // Next.js can normalize nextUrl to localhost behind a reverse proxy.
      // The incoming Host identifies the browser-facing origin instead.
      const source = new URL(origin);
      if (!["http:", "https:"].includes(source.protocol) || source.host !== request.headers.get("host")) {
        return NextResponse.json({ detail: "Request origin is not allowed." }, { status: 403 });
      }
    } catch {
      return NextResponse.json({ detail: "Request origin is not allowed." }, { status: 403 });
    }
  }
  const target = new URL(`${backendBaseUrl.replace(/\/$/, "")}/${path}`);
  target.search = request.nextUrl.search;

  const headers = new Headers({ "Content-Type": "application/json" });
  const cookie = request.headers.get("cookie");
  if (cookie) headers.set("cookie", cookie);
  const apiKey = backendApiKey();
  if (apiKey) {
    headers.set("x-repo-intelligence-key", apiKey);
  }

  const response = await fetch(target, {
    method: request.method,
    headers,
    body: ["GET", "HEAD"].includes(request.method) ? undefined : await request.text(),
    cache: "no-store"
  });

  const responseHeaders = new Headers({ "Content-Type": "application/json", "Cache-Control": "no-store" });
  const requestId = response.headers.get('x-request-id');
  if (requestId) responseHeaders.set('x-request-id', requestId);
  for (const cookie of response.headers.getSetCookie()) responseHeaders.append("Set-Cookie", cookie);
  return new NextResponse(response.body, {
    status: response.status,
    headers: responseHeaders
  });
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
