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
  const joined = (context.params.path || []).join("/");
  const search = req.nextUrl.search || "";
  const targetUrl = `${resolveBackendBase()}/api/v1/${joined}${search}`;

  const forwardHeaders = new Headers();
  const contentType = req.headers.get("content-type");
  const accept = req.headers.get("accept");
  const auth = req.headers.get("authorization");
  if (contentType) forwardHeaders.set("content-type", contentType);
  if (accept) forwardHeaders.set("accept", accept);
  if (auth) forwardHeaders.set("authorization", auth);

  const hasBody = !["GET", "HEAD"].includes(req.method.toUpperCase());
  const bodyBuffer = hasBody ? await req.arrayBuffer() : undefined;

  try {
    const upstream = await fetch(targetUrl, {
      method: req.method,
      headers: forwardHeaders,
      body: bodyBuffer && bodyBuffer.byteLength > 0 ? bodyBuffer : undefined,
      cache: "no-store",
      signal: req.signal,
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

    return new Response(upstream.body, {
      status: upstream.status,
      headers: respHeaders,
    });
  } catch (err) {
    if (req.signal.aborted || (err instanceof Error && err.name === "AbortError")) {
      return new Response(null, { status: 499 });
    }
    return Response.json(
      {
        error: {
          code: "backend_unreachable",
          message: `LeadX backend is unreachable at ${resolveBackendBase()}`,
          detail: err instanceof Error ? err.message : "Connection failed",
        },
      },
      { status: 502 }
    );
  }
}

export const GET = forwardRequest;
export const POST = forwardRequest;
export const PUT = forwardRequest;
export const PATCH = forwardRequest;
export const DELETE = forwardRequest;
export const OPTIONS = forwardRequest;
