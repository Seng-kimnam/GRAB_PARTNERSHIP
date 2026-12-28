// Run it with: node --test supabase/functions/send-mail/index.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { handle } from "./index.ts";

const KEYS = { SUPABASE_SECRET_KEYS: '{"default":"test-key-1","second":"test-key-2"}', SUPABASE_SERVICE_ROLE_KEY: "test-old-key" };
const ORDER = { user: "proposals@example.com", password: "app-password", to: "dara@example.org", mail: "Subject: Hi\n\nHello\n.\n.. two\nBye\n" };

/** A made-up Gmail. `answers` changes what it says to a command, null means it hangs up. `said` holds what we told it. */
function gmail(answers = {}) {
  const toGmail = new TransformStream(), toUs = new TransformStream();
  const said = [], out = toUs.writable.getWriter();
  const state = { said, closed: 0 };
  const good = { hello: "220 made-up\r\n", EHLO: "250-made-up\r\n250-AUTH PLAIN\r\n250 SIZE 100\r\n", AUTH: "235 ok\r\n",
    MAIL: "250 ok\r\n", RCPT: "250 ok\r\n", DATA: "354 go\r\n", ".": "250 ok\r\n", QUIT: "221 bye\r\n", ...answers };
  const speak = async (command) => {
    if (good[command] === null) return out.close();
    for (const piece of good[command].match(/[^]{1,7}/g)) await out.write(new TextEncoder().encode(piece)); // the network cuts anywhere
  };
  (async () => {
    await speak("hello");
    let heard = "", inMail = false;
    for await (const piece of toGmail.readable) {
      heard += new TextDecoder().decode(piece);
      for (let end; (end = heard.indexOf(inMail ? "\r\n.\r\n" : "\r\n")) >= 0;) {
        const line = heard.slice(0, end);
        heard = heard.slice(end + (inMail ? 5 : 2));
        said.push(line);
        const command = inMail ? "." : line.split(" ")[0];
        inMail = command === "DATA" && good.DATA?.startsWith("354");
        await speak(command);
      }
    }
  })().catch(() => {});
  state.connect = async () => ({ readable: toUs.readable, writable: toGmail.writable, close: () => { state.closed++; } });
  return state;
}

async function send(server, { order = ORDER, key = "test-key-1", timeLimit, method = "POST", keys = KEYS } = {}) {
  const lines = [], warn = console.warn;
  console.warn = (line) => lines.push(line);
  try {
    const body = method === "POST" ? (typeof order === "string" ? order : JSON.stringify(order)) : undefined;
    const request = new Request("https://project.supabase.co/functions/v1/send-mail", { method, body, headers: key ? { apikey: key } : {} });
    const response = await handle(request, server.connect, (name) => keys[name], timeLimit);
    return { status: response.status, ...(await response.json()), log: lines.join("\n") };
  } finally {
    console.warn = warn;
  }
}

test("gives the whole mail to Gmail", async () => {
  const server = gmail();
  assert.deepEqual(await send(server), { status: 200, ok: true, log: "" });
  assert.deepEqual(server.said.slice(0, 6), ["EHLO event-partner", `AUTH PLAIN ${btoa("\0proposals@example.com\0app-password")}`,
    "MAIL FROM:<proposals@example.com>", "RCPT TO:<dara@example.org>", "DATA", "Subject: Hi\r\n\r\nHello\r\n..\r\n... two\r\nBye"]);
  assert.equal(server.closed, 1);
});

test("every secret key of the project works, any other key does not", async () => {
  for (const key of ["test-key-1", "test-key-2", "test-old-key"]) assert.equal((await send(gmail(), { key })).status, 200);
  for (const key of ["", "test-key", "test-key-1x", "undefined", "null"]) {
    const server = gmail();
    assert.equal((await send(server, { key })).status, 401);
    assert.deepEqual(server.said, []);
  }
  for (const key of ["", "undefined"]) assert.equal((await send(gmail(), { key, keys: {} })).status, 401); // no keys at all: closed for everyone
});

test("an address can't hold another command, and a wrong request never reaches Gmail", async () => {
  const bad = [{ to: "a@b.com>\r\nRCPT TO:<x@y.com" }, { to: "a@b.com\n" }, { to: "a b@c.com" }, { to: "" }, { to: ["a@b.com"] }, { to: "a@b.com,c@d.com@e" },
    { user: "x>@y.com" }, { password: "" }, { mail: "" }, { mail: 5 }, { mail: "x".repeat(1_000_001) }];
  for (const order of [...bad.map((part) => ({ ...ORDER, ...part })), "not json", "null", "[]"]) {
    const server = gmail();
    assert.equal((await send(server, { order })).status, 400, JSON.stringify(order).slice(0, 80));
    assert.deepEqual(server.said, []);
  }
  assert.equal((await send(gmail(), { method: "GET" })).status, 405);
});

test("says if it can work later", async () => {
  const cases = [
    [{ hello: "421 busy\r\n" }, 503, "hello 421"],
    [{ AUTH: "535-5.7.8 Username and Password not accepted\r\n535 5.7.8 proposals@example.com\r\n" }, 502, "login 535"],
    [{ AUTH: "454 4.7.0 Too many login attempts\r\n" }, 503, "login 454"],
    [{ RCPT: "550 no such user dara@example.org\r\n" }, 502, "receiver 550"],
    [{ DATA: "451 later\r\n" }, 503, "mail 451"],
    [{ ".": "550 5.4.5 Daily user sending limit exceeded\r\n" }, 502, "mail 550"],
    [{ ".": "421 later\r\n" }, 503, "mail 421"],
    [{ hello: null }, 503, "no connection"],
    [{ DATA: null }, 503, "no connection"],
    [{ ".": null }, 502, "no answer"], // Gmail has the mail, so maybe it was sent
  ];
  for (const [answers, status, error] of cases) {
    const server = gmail(answers), result = await send(server);
    assert.deepEqual([result.status, result.error], [status, error]);
    assert.equal(server.closed, 1);
    assert.equal(result.log, `mail not sent: ${error}`); // no address, password or text
  }
});

test("never waits for ever", async () => {
  const server = { connect: () => new Promise(() => {}) };
  assert.deepEqual(await send(server, { timeLimit: 20 }), { status: 503, error: "no connection", log: "mail not sent: no connection" });
  assert.equal((await send({ connect: async () => { throw new Error("refused 1.2.3.4"); } })).error, "no connection");
  const silent = gmail({ ".": "250-still working\r\n" }); // the mail is given, but the last line never comes
  assert.deepEqual([(await send(silent, { timeLimit: 50 })).status, silent.closed], [502, 1]);
});
