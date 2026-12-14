import { NextResponse, type NextRequest } from "next/server";
import { SESSION_COOKIE, verifySessionToken } from "@/lib/session";

// The first gate: every page and API route needs a valid login cookie, except
// the login page itself. Each data read and every action checks again on the
// server (src/lib/auth.ts), so this is not the only check.
export async function proxy(request: NextRequest) {
  const ok = await verifySessionToken(request.cookies.get(SESSION_COOKIE)?.value);
  if (ok) return NextResponse.next();
  if (request.nextUrl.pathname.startsWith("/api/")) {
    return NextResponse.json({ error: "not signed in" }, { status: 401 });
  }
  const login = new URL("/login", request.url);
  return NextResponse.redirect(login);
}

export const config = {
  matcher: [
    // Everything except the login page, Next's own files, the icon and robots.txt.
    "/((?!login|_next/static|_next/image|favicon\\.ico|robots\\.txt).*)",
  ],
};
