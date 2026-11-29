import { vi } from "vitest";

const API_BASE_URL = "http://api.test/api/v1";

export interface ApiCall {
  method: string;
  path: string;
  body: unknown;
}

type RouteHandler = (call: ApiCall) => unknown;

/** A deferred value: the test decides when a request finishes. */
export function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

/**
 * Stubs `fetch` with handlers keyed by "METHOD /path" (path without the API base).
 * A handler returns the JSON body, a `Response`, or a promise of either; `undefined` means 204.
 */
export function mockApi(routes: Record<string, RouteHandler>) {
  const calls: ApiCall[] = [];
  const fetchMock = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    const path = url.startsWith(API_BASE_URL) ? url.slice(API_BASE_URL.length) : url;
    const body = typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : null;
    const call = { method, path, body };
    calls.push(call);
    const handler = routes[`${method} ${path}`];
    if (!handler) {
      throw new Error(`Unexpected request: ${method} ${path}`);
    }
    const result = await handler(call);
    if (result instanceof Response) {
      return result;
    }
    if (result === undefined) {
      return new Response(null, { status: 204 });
    }
    return new Response(JSON.stringify(result), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return {
    calls,
    callsTo: (method: string, path: string) =>
      calls.filter((call) => call.method === method && call.path === path),
  };
}
