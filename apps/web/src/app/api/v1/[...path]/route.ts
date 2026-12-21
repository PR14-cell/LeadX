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
  const joined = segments.map((seg) => encodeURIComponent(seg)).join("/");
  const search = req.nextUrl.search || "";
  const targetUrl = `${resolveBackendBase()}/api/v1/${joined}${search}`;

  const forwardHeaders = new Headers();
  const forwardReqHeaders = [
    "content-type",
    "accept",
    "authorization",
    "cookie",
    "x-forwarded-proto",
    "x-forwarded-for",
    "x-real-ip",
    "user-agent",
  ];
  for (const name of forwardReqHeaders) {
    const val = req.headers.get(name);
    if (val) forwardHeaders.set(name, val);
  }

  const MAX_BODY_BYTES = 10 * 1024 * 1024;
  const methodUpper = req.method.toUpperCase();
  const hasBody = !["GET", "HEAD"].includes(methodUpper);
  const contentLength = Number(req.headers.get("content-length") || "0");
  if (hasBody && contentLength > MAX_BODY_BYTES) {
    return Response.json(
      { error: { code: "payload_too_large", message: "Request body exceeds 10 MB limit." } },
      { status: 413 }
    );
  }
  const bodyBuffer = hasBody ? await req.arrayBuffer() : undefined;
  if (bodyBuffer && bodyBuffer.byteLength > MAX_BODY_BYTES) {
    return Response.json(
      { error: { code: "payload_too_large", message: "Request body exceeds 10 MB limit." } },
      { status: 413 }
    );
  }

  const ac = new AbortController();
  const onAbort = () => ac.abort();
  if (req.signal.aborted) {
    return new Response(null, { status: 499 });
  }
  req.signal.addEventListener("abort", onAbort, { once: true });
  let handedOffToStream = false;

  try {
    const upstream = await fetch(targetUrl, {
      method: req.method,
      headers: forwardHeaders,
      body: bodyBuffer && bodyBuffer.byteLength > 0 ? bodyBuffer : undefined,
      cache: "no-store",
      redirect: "manual",
      signal: ac.signal,
    });

    const respHeaders = new Headers();
    const passthrough = [
      "content-type",
      "content-disposition",
      "cache-control",
      "x-accel-buffering",
      "retry-after",
      "www-authenticate",
      "location",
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

    const noBodyStatus =
      methodUpper === "HEAD" ||
      upstream.status === 204 ||
      upstream.status === 205 ||
      upstream.status === 304;
    if (noBodyStatus || !upstream.body) {
      return new Response(null, {
        status: upstream.status,
        headers: respHeaders,
      });
    }

    const reader = upstream.body.getReader();
    const cleanup = () => {
      req.signal.removeEventListener("abort", onAbort);
    };
    const proxyStream = new ReadableStream<Uint8Array>({
      async pull(controller) {
        try {
          const { value, done } = await reader.read();
          if (done) {
            cleanup();
            controller.close();
            return;
          }
          controller.enqueue(value);
        } catch (err) {
          cleanup();
          controller.error(err);
        }
      },
      cancel(reason) {
        cleanup();
        ac.abort();
        return reader.cancel(reason).catch(() => {});
      },
    });
    handedOffToStream = true;
    return new Response(proxyStream, {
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
    if (!handedOffToStream) {
      req.signal.removeEventListener("abort", onAbort);
    }
  }
}

export const GET = forwardRequest;
export const POST = forwardRequest;
export const PUT = forwardRequest;
export const PATCH = forwardRequest;
export const DELETE = forwardRequest;
export const OPTIONS = forwardRequest;
