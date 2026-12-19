import { NextRequest, NextResponse } from "next/server";
import { webHeaders } from "@/lib/web-session";

export async function proxy(request: NextRequest) {
  const path = request.nextUrl.pathname;
  if (path === "/api/phone" || path.startsWith("/api/phone/")) return NextResponse.next();
  if (["/health", "/telegram", "/api/telegram-top", "/api/telegram-assistant", "/manifest.webmanifest",
       "/icon.svg", "/jobpilot-192.png", "/jobpilot-512.png"].includes(path) || path.startsWith("/api/telegram-assistant/"))
    return NextResponse.next();
  const password = process.env.LOGIN_PASSWORD || "";
  const hosted = process.env.HOSTED_MODE === "true";
  if (!password && !hosted) return NextResponse.next();
  if (password.length < 16)
    return new NextResponse("Access is not configured", {status: 503});
  if (path === "/login" || path === "/api/auth") return NextResponse.next();
  const headers = webHeaders(request);
  if (headers) {
    if (path !== "/admin" && path !== "/android") return NextResponse.next();
    try {
      const api = process.env.API_INTERNAL_URL || "http://127.0.0.1:8000";
      const me = await fetch(api + "/account", {headers, cache:"no-store", redirect:"error", signal:AbortSignal.timeout(8000)});
      if (me.ok) {
        if ((await me.json()).role === "superadmin") return NextResponse.next();
        return new NextResponse("Доступ только для суперадмина", {status:403});
      }
      if (me.status !== 401) throw new Error();
    } catch {
      return new NextResponse("Не удалось проверить доступ", {status:503});
    }
  }
  if (!path.startsWith("/api/") && request.headers.get("accept")?.includes("text/html")) {
    const next = encodeURIComponent(path + request.nextUrl.search);
    const origin = process.env.APP_ORIGIN || request.nextUrl.protocol + "//" + request.headers.get("host");
    return NextResponse.redirect(new URL("/login?next=" + next, origin), {
      status: 303, headers: {"Cache-Control":"no-store"}
    });
  }
  return new NextResponse("Authentication required", {status: 401, headers: {"Cache-Control": "no-store"}});
}

export const config = {matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"]};
