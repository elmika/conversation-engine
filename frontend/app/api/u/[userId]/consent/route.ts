import { NextRequest } from "next/server";
import { proxyJson } from "@/lib/bff";

interface Params {
  params: Promise<{ userId: string }>;
}

/** GET /api/u/[userId]/consent — check whether this learner has consented */
export async function GET(_request: NextRequest, { params }: Params) {
  const { userId } = await params;
  return proxyJson(`/u/${userId}/consent`);
}
