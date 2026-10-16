import { NextRequest, NextResponse } from "next/server";

export const maxDuration = 120;

const backendBaseUrl = process.env.BACKEND_API_BASE_URL || "http://127.0.0.1:8000";
const backendApiKey = process.env.BACKEND_API_KEY || "";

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
  if (backendApiKey) {
    headers.set("x-repo-intelligence-key", backendApiKey);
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
