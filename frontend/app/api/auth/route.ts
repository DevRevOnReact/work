import {NextRequest, NextResponse} from "next/server";
import {sameOrigin} from "@/lib/request-security";
import {cookieName} from "@/lib/web-session";

async function auth(req: NextRequest) {
  if (!sameOrigin(req)) return new NextResponse(null, {status: 403});
  const login = req.method === "POST";
  const headers = new Headers({"Content-Type": "application/json", Authorization: "Bearer " + process.env.API_TOKEN});
  const api = process.env.API_INTERNAL_URL || "http://127.0.0.1:8000";
  const response = NextResponse.json({ok: true}, {headers: {"Cache-Control": "no-store"}});
  try {
    let body: string | undefined;
    if (login) {
      const size = Number(req.headers.get("content-length"));
      if (!size || size > 8192) return new NextResponse(null, {status: 413});
      const data = await req.json();
      if (typeof data?.login !== "string" || typeof data?.password !== "string") return new NextResponse(null, {status: 400});
      body = JSON.stringify({login: data.login, password: data.password});
    } else {
      const token = req.cookies.get(cookieName)?.value;
      if (!token) return response;
      headers.set("X-JobPilot-Session", token);
    }
    const result = await fetch(api + (login ? "/auth/login" : "/auth/logout"), {
      headers, body, method: req.method, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(12000),
    });
    if (!result.ok && (login || result.status !== 401)) return new NextResponse(null, {status: result.status});
    if (login) {
      const {token} = await result.json();
      if (!/^[\w-]{43}$/.test(token)) throw new Error();
      response.cookies.set(cookieName, token, {httpOnly: true, path: "/", sameSite: "lax", maxAge: 604800,
        secure: req.headers.get("origin")!.startsWith("https://")});
    } else response.cookies.delete(cookieName);
    return response;
  } catch {
    return new NextResponse(null, {status: 503});
  }
}
export {auth as POST, auth as DELETE};
