// Run it with: node --test cloudflare/worker.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import door from "./worker.js";

const HERE = "https://api.example.workers.dev";
const env = { ORIGIN_URL: "https://backend.example.com", ORIGIN_SECRET: "test-secret" };

// Sends one request through the front door. `sent` is what the backend would get
async function send(path, options, answer = new Response("ok")) {
  const realFetch = globalThis.fetch;
  let sent;
  globalThis.fetch = async (url, init) => { sent = { url: String(url), ...init }; return answer; };
  try {
    return { response: await door.fetch(new Request(HERE + path, options), env), sent };
  } finally {
    globalThis.fetch = realFetch;
  }
}

test("adds the secret and keeps the rest of the request", async () => {
  const { sent } = await send("/api/v1/x?a=1", { method: "POST", body: "hello", headers: { Authorization: "Bearer x" } });
  assert.equal(sent.url, "https://backend.example.com/api/v1/x?a=1");
  assert.equal(sent.method, "POST");
  assert.equal(await new Response(sent.body).text(), "hello");
  assert.equal(sent.headers.get("authorization"), "Bearer x");
  assert.equal(sent.headers.get("x-origin-secret"), "test-secret");
  assert.equal(sent.cache, "no-store");
});

test("a false secret from a visitor is replaced", async () => {
  const { sent } = await send("/", { headers: { "X-Origin-Secret": "false" } });
  assert.equal(sent.headers.get("x-origin-secret"), "test-secret");
});

test("the secret never goes to another website", async () => {
  for (const path of ["//evil.com/x", "//evil.com:444/x", "/\\evil.com/x", "/@evil.com/x", "/http://evil.com/x"]) {
    const { sent } = await send(path);
    assert.equal(new URL(sent.url).host, "backend.example.com", path);
  }
});

test("the answer comes back unchanged", async () => {
  const answer = new Response("hello", { status: 418, headers: { "x-any": "1" } });
  const { response } = await send("/", {}, answer);
  assert.equal(response, answer);
});

test("a redirect to the backend stays on this address", async () => {
  const headers = { location: "http://backend.example.com/new?a=1", "x-any": "1" };
  const { response } = await send("/old", {}, new Response(null, { status: 307, headers }));
  assert.equal(response.status, 307);
  assert.deepEqual([...response.headers], [["location", `${HERE}/new?a=1`], ["x-any", "1"]]);
});

test("a link to another website stays the same", async () => {
  const { response } = await send("/", {}, new Response(null, { status: 302, headers: { location: "https://t.me/bot" } }));
  assert.equal(response.headers.get("location"), "https://t.me/bot");
});
