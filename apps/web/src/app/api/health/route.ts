import { NextResponse } from "next/server";

/**
 * Health endpoint exposed by Next.js (used by Docker Compose healthcheck).
 * Per MTS §10.
 */
export async function GET() {
  return NextResponse.json({
    status: "ok",
    service: "docintel-web",
    timestamp: new Date().toISOString(),
  });
}