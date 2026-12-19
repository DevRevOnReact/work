import {createHash, timingSafeEqual} from "node:crypto";
import type {NextRequest} from "next/server";

export const cookieName = "jobpilot_session";

export function webHeaders(request: NextRequest): Headers | null {
  const headers = new Headers();
  if (process.env.API_TOKEN) headers.set("Authorization", "Bearer " + process.env.API_TOKEN);
  const password = process.env.LOGIN_PASSWORD || "";
  if (!password && process.env.HOSTED_MODE !== "true") return headers;
  if (password.length < 16) return null;
  const token = request.cookies.get(cookieName)?.value;
  if (token !== undefined) {
    if (!/^[\w-]{43}$/.test(token)) return null;
    headers.set("X-JobPilot-Session", token);
    return headers;
  }
  // Existing deployment checks and owner scripts still use HTTP Basic.
  if (request.headers.has("sec-fetch-mode")) return null;
  const hash = (s: string) => createHash("sha256").update(s).digest();
  const expected = (process.env.LOGIN_USER || "jobpilot") + ":" + password;
  const auth = request.headers.get("authorization") || "";
  if (auth.startsWith("Basic ") && timingSafeEqual(hash(expected), hash(Buffer.from(auth.slice(6), "base64").toString("utf8"))))
    return headers;
  return null;
}
