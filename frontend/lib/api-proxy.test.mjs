import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_UPSTREAM_API_URL,
  buildApiUrl,
  buildUpstreamUrl,
  getUpstreamApiUrl,
  proxyApiRequest,
} from "./api-proxy.ts";

test("buildApiUrl uses same-origin proxy path in the browser", () => {
  assert.equal(buildApiUrl("/requests?sort=newest", true, {}), "/api/v1/requests?sort=newest");
  assert.equal(buildApiUrl("requests?sort=newest", true, {}), "/api/v1/requests?sort=newest");
});

test("buildApiUrl uses upstream URL on the server", () => {
  assert.equal(
    buildApiUrl("/requests?sort=newest", false, {}),
    "https://api.event-partner.workers.dev/api/v1/requests?sort=newest",
  );
  assert.equal(
    buildApiUrl("/requests?sort=newest", false, { NEXT_PUBLIC_API_URL: "http://localhost:8000/api/v1/" }),
    "http://localhost:8000/api/v1/requests?sort=newest",
  );
});

test("getUpstreamApiUrl falls back to default workers.dev API when relative or empty", () => {
  assert.equal(getUpstreamApiUrl({}), DEFAULT_UPSTREAM_API_URL);
  assert.equal(getUpstreamApiUrl({ NEXT_PUBLIC_API_URL: "/api/v1" }), DEFAULT_UPSTREAM_API_URL);
  assert.equal(
    getUpstreamApiUrl({
      API_URL: "https://api.event-partner.workers.dev/api/v1/",
      NEXT_PUBLIC_API_URL: "http://localhost:8000/api/v1",
    }),
    "https://api.event-partner.workers.dev/api/v1",
  );
});

test("buildUpstreamUrl preserves query strings and rejects path traversal", () => {
  assert.equal(
    buildUpstreamUrl(["requests"], "?sort=newest", DEFAULT_UPSTREAM_API_URL),
    "https://api.event-partner.workers.dev/api/v1/requests?sort=newest",
  );
  assert.throws(() => buildUpstreamUrl([], "", DEFAULT_UPSTREAM_API_URL));
  assert.throws(() => buildUpstreamUrl(["..", "admin"], "", DEFAULT_UPSTREAM_API_URL));
  assert.throws(() => buildUpstreamUrl(["requests/1"], "", DEFAULT_UPSTREAM_API_URL));
});

test("proxyApiRequest forwards auth and query string without leaking origin or cookie", async () => {
  let capturedUrl = "";
  let capturedInit;

  const mockFetch = async (input, init) => {
    capturedUrl = String(input);
    capturedInit = init;
    return new Response(JSON.stringify({ items: [] }), {
      status: 200,
      headers: {
        "content-type": "application/json",
        "content-encoding": "gzip",
        "access-control-allow-origin": "https://other.example",
      },
    });
  };

  const incoming = new Request("http://localhost:3000/api/v1/requests?sort=newest", {
    method: "GET",
    headers: {
      authorization: "Bearer test-token",
      origin: "http://localhost:3000",
      cookie: "session=secret",
    },
  });

  const res = await proxyApiRequest(incoming, ["requests"], "?sort=newest", mockFetch, {});

  assert.equal(capturedUrl, "https://api.event-partner.workers.dev/api/v1/requests?sort=newest");
  assert.equal(capturedInit.method, "GET");
  assert.equal(capturedInit.headers.get("authorization"), "Bearer test-token");
  assert.equal(capturedInit.headers.get("origin"), null);
  assert.equal(capturedInit.headers.get("cookie"), null);
  assert.equal(res.status, 200);
  assert.equal(res.headers.get("content-type"), "application/json");
  assert.equal(res.headers.get("content-encoding"), null);
  assert.equal(res.headers.get("access-control-allow-origin"), null);
  assert.deepEqual(await res.json(), { items: [] });
});

test("proxyApiRequest forwards POST body and upstream error status", async () => {
  let capturedBody = "";

  const mockFetch = async (_input, init) => {
    capturedBody = new TextDecoder().decode(init.body);
    return Response.json({ detail: "over_budget" }, { status: 409 });
  };

  const incoming = new Request("http://localhost:3000/api/v1/requests/123/approve", {
    method: "POST",
    headers: {
      authorization: "Bearer test-token",
      "content-type": "application/json",
    },
    body: JSON.stringify({ package_id: 2 }),
  });

  const res = await proxyApiRequest(incoming, ["requests", "123", "approve"], "", mockFetch, {});

  assert.equal(capturedBody, JSON.stringify({ package_id: 2 }));
  assert.equal(res.status, 409);
  assert.deepEqual(await res.json(), { detail: "over_budget" });
});

test("proxyApiRequest handles invalid paths, 204 responses, and upstream errors", async () => {
  const badPath = await proxyApiRequest(
    new Request("http://localhost:3000/api/v1/../secret"),
    ["..", "secret"],
    "",
    async () => new Response(null, { status: 200 }),
    {},
  );
  assert.equal(badPath.status, 400);

  const emptyRes = await proxyApiRequest(
    new Request("http://localhost:3000/api/v1/admin/bot-answers/1", { method: "DELETE" }),
    ["admin", "bot-answers", "1"],
    "",
    async () => new Response(null, { status: 204 }),
    {},
  );
  assert.equal(emptyRes.status, 204);

  const unreachable = await proxyApiRequest(
    new Request("http://localhost:3000/api/v1/requests?sort=newest"),
    ["requests"],
    "?sort=newest",
    async () => {
      throw new Error("network down");
    },
    {},
  );
  assert.equal(unreachable.status, 502);
  assert.deepEqual(await unreachable.json(), { detail: "upstream_unreachable" });
});
