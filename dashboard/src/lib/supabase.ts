import "server-only";

// Thin client for Supabase's REST API with the secret key. Server only: the
// browser never talks to Supabase (SPEC.md section 5). Errors carry the status
// and Postgres error code only, never response text.

export class SupabaseError extends Error {
  constructor(
    public status: number,
    public code: string | null,
  ) {
    super(`Supabase request failed (HTTP ${status}${code ? `, ${code}` : ""})`);
  }
}

type Params = Record<string, string>;

function config(): { base: string; key: string } {
  const base = (process.env.SUPABASE_URL ?? "").replace(/\/+$/, "");
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY ?? "";
  if (!base || !key) throw new Error("SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY is not set");
  return { base, key };
}

async function request(
  method: string,
  path: string,
  { params, body, prefer }: { params?: Params; body?: unknown; prefer?: string } = {},
): Promise<Response> {
  const { base, key } = config();
  const url = new URL(`${base}${path}`);
  for (const [k, v] of Object.entries(params ?? {})) url.searchParams.append(k, v);
  const headers: Record<string, string> = { apikey: key, Authorization: `Bearer ${key}` };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (prefer) headers.Prefer = prefer;
  const response = await fetch(url, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  if (!response.ok) {
    let code: string | null = null;
    try {
      const data = (await response.json()) as { code?: unknown };
      code = typeof data.code === "string" ? data.code.slice(0, 20) : null;
    } catch {
      // not JSON
    }
    throw new SupabaseError(response.status, code);
  }
  return response;
}

/** Rows from a table. params use PostgREST syntax: { select: "id,title", status: "eq.new" }. */
export async function select<T>(table: string, params: Params = {}): Promise<T[]> {
  return (await request("GET", `/rest/v1/${table}`, { params })).json() as Promise<T[]>;
}

/** Rows and the total count (for pages and tab counters). */
export async function selectCounted<T>(table: string, params: Params = {}): Promise<{ rows: T[]; total: number }> {
  const response = await request("GET", `/rest/v1/${table}`, { params, prefer: "count=exact" });
  const range = response.headers.get("content-range") ?? "";
  const total = Number(range.split("/")[1]);
  return { rows: (await response.json()) as T[], total: Number.isFinite(total) ? total : 0 };
}

export async function count(table: string, params: Params = {}): Promise<number> {
  const response = await request("HEAD", `/rest/v1/${table}`, { params, prefer: "count=exact" });
  const total = Number((response.headers.get("content-range") ?? "").split("/")[1]);
  return Number.isFinite(total) ? total : 0;
}

export async function insert(table: string, rows: unknown, opts: { onConflict?: string; merge?: boolean } = {}) {
  const prefer = ["return=minimal"];
  if (opts.merge) prefer.push("resolution=merge-duplicates");
  await request("POST", `/rest/v1/${table}`, {
    params: opts.onConflict ? { on_conflict: opts.onConflict } : {},
    body: rows,
    prefer: prefer.join(","),
  });
}

export async function update(table: string, filters: Params, values: Record<string, unknown>) {
  if (Object.keys(filters).length === 0) throw new Error("refusing to update without a filter");
  await request("PATCH", `/rest/v1/${table}`, { params: filters, body: values, prefer: "return=minimal" });
}

export async function remove(table: string, filters: Params) {
  if (Object.keys(filters).length === 0) throw new Error("refusing to delete without a filter");
  await request("DELETE", `/rest/v1/${table}`, { params: filters });
}

export async function rpc<T>(fn: string, args: Record<string, unknown> = {}): Promise<T> {
  const response = await request("POST", `/rest/v1/rpc/${fn}`, { body: args });
  const text = await response.text();
  return (text ? JSON.parse(text) : null) as T;
}

/** Objects in a private Storage bucket (names only). */
export async function storageList(bucket: string, prefix = ""): Promise<{ name: string }[]> {
  const response = await request("POST", `/storage/v1/object/list/${bucket}`, {
    body: { prefix, limit: 100, offset: 0, sortBy: { column: "name", order: "asc" } },
  });
  return (await response.json()) as { name: string }[];
}

/** One object from a private Storage bucket, as bytes. Refuses anything over maxBytes. */
export async function storageDownload(bucket: string, name: string, maxBytes = 5_000_000): Promise<Buffer> {
  const path = name.split("/").map(encodeURIComponent).join("/");
  const response = await request("GET", `/storage/v1/object/${bucket}/${path}`);
  const bytes = Buffer.from(await response.arrayBuffer());
  if (bytes.length === 0 || bytes.length > maxBytes) throw new Error(`storage object has an unexpected size (${bytes.length} bytes)`);
  return bytes;
}
