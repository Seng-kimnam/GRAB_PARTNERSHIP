// The front door of the backend. It runs on Cloudflare and adds a secret header to every request.
// The backend answers only requests with that header, so nobody can go around this address.
// ORIGIN_URL is in wrangler.toml. ORIGIN_SECRET is a secret in Cloudflare. Never write it here.
export default {
  async fetch(request, env) {
    const here = new URL(request.url);
    const origin = new URL(env.ORIGIN_URL);

    // Change only the server name. The secret must never go to another website, also not with a path like //evil.com
    const target = new URL(here);
    target.protocol = origin.protocol;
    target.hostname = origin.hostname;
    target.port = origin.port;

    const headers = new Headers(request.headers);
    headers.delete("host");
    headers.set("X-Origin-Secret", env.ORIGIN_SECRET); // also replaces a false one from a visitor

    // no-store: staff data is never kept in Cloudflare's cache
    const answer = await fetch(target, { method: request.method, headers, body: request.body, redirect: "manual", cache: "no-store" });

    // The answer goes back unchanged. Only a redirect to the backend is changed, so people stay on this address
    const location = answer.headers.get("location");
    const next = location && new URL(location, target);
    if (!next || next.host !== origin.host) return answer;
    const response = new Response(answer.body, answer);
    response.headers.set("location", here.origin + next.pathname + next.search + next.hash);
    return response;
  },
};
