import { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

function resolveBackendBase(): string {
  const raw =
    process.env.INTERNAL_API_URL ||
    process.env.API_INTERNAL_URL ||
    "http://127.0.0.1:8000";
  return raw.replace(/\/+$/, "");
}

async function forwardRequest(
  req: NextRequest,
  context: { params: { path: string[] } }
): Promise<Response> {
  const segments = context.params.path || [];
  const hasUnsafeSegment = segments.some(
    (seg) => !seg || seg === "." || seg === ".." || seg.includes("..") || seg.includes("\\")
  );
  if (hasUnsafeSegment) {
    return Response.json(
      { error: { code: "invalid_path", message: "Invalid API path." } },
      { status: 400 }
    );
  }
  const joined = segments.join("/");
  const search = req.nextUrl.search || "";
  const targetUrl = `${resolveBackendBase()}/api/v1/${joined}${search}`;

  const forwardHeaders = new Headers();
  const contentType = req.headers.get("content-type");
  const accept = req.headers.get("accept");
  const auth = req.headers.get("authorization");
  const cookie = req.headers.get("cookie");
  const forwardedProto = req.headers.get("x-forwarded-proto");
  if (contentType) forwardHeaders.set("content-type", contentType);
  if (accept) forwardHeaders.set("accept", accept);
  if (auth) forwardHeaders.set("authorization", auth);
  if (cookie) forwardHeaders.set("cookie", cookie);
  if (forwardedProto) forwardHeaders.set("x-forwarded-proto", forwardedProto);

  const hasBody = !["GET", "HEAD"].includes(req.method.toUpperCase());
  const bodyBuffer = hasBody ? await req.arrayBuffer() : undefined;

  const ac = new AbortController();
  const onAbort = () => ac.abort();
  if (req.signal.aborted) {
    return new Response(null, { status: 499 });
  }
  req.signal.addEventListener("abort", onAbort, { once: true });

  try {
    const upstream = await fetch(targetUrl, {
      method: req.method,
      headers: forwardHeaders,
      body: bodyBuffer && bodyBuffer.byteLength > 0 ? bodyBuffer : undefined,
      cache: "no-store",
      signal: ac.signal,
    });

    const respHeaders = new Headers();
    const passthrough = [
      "content-type",
      "content-disposition",
      "cache-control",
      "x-accel-buffering",
    ];
    for (const h of passthrough) {
      const val = upstream.headers.get(h);
      if (val) respHeaders.set(h, val);
    }
    const setCookies =
      typeof upstream.headers.getSetCookie === "function"
        ? upstream.headers.getSetCookie()
        : [];
    if (setCookies.length > 0) {
      for (const c of setCookies) {
        respHeaders.append("set-cookie", c);
      }
    } else {
      const singleCookie = upstream.headers.get("set-cookie");
      if (singleCookie) respHeaders.set("set-cookie", singleCookie);
    }
    if (!respHeaders.has("cache-control")) {
      respHeaders.set("cache-control", "no-store, no-cache, must-revalidate");
    }

    return new Response(upstream.body, {
      status: upstream.status,
      headers: respHeaders,
    });
  } catch (err) {
    if (ac.signal.aborted || req.signal.aborted || (err instanceof Error && err.name === "AbortError")) {
      return new Response(null, { status: 499 });
    }
    const detail = err instanceof Error ? err.message : "Connection failed";
    console.error("[LeadX proxy error]", targetUrl, detail);
    return Response.json(
      {
        error: {
          code: "backend_unreachable",
          message: "LeadX backend API is currently unreachable.",
        },
      },
      { status: 502 }
    );
  } finally {
    req.signal.removeEventListener("abort", onAbort);
  }
}

export const GET = forwardRequest;
export const POST = forwardRequest;
export const PUT = forwardRequest;
export const PATCH = forwardRequest;
export const DELETE = forwardRequest;
export const OPTIONS = forwardRequest;
