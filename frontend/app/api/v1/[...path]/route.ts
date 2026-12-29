import type { NextRequest } from "next/server";
import { proxyApiRequest } from "@/lib/api-proxy";

export const runtime = "edge";

type RouteParams = {
  params: Promise<{ path: string[] }>;
};

async function handle(request: NextRequest, { params }: RouteParams) {
  const { path } = await params;
  return proxyApiRequest(request, path, request.nextUrl.search);
}

export const GET = handle;
export const POST = handle;
export const PUT = handle;
export const PATCH = handle;
export const DELETE = handle;
