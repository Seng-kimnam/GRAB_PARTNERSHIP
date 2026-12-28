// Gives one finished mail to Gmail, and Gmail sends it. Render blocks the mail ports, so the live backend can't do this itself (D-83).
// Only our backend can use it: it must know the Supabase secret key. Nothing is saved, and no address, password or text is logged.
// How to put a change live: docs/CHANNELS.md, part D. The tests: node --test supabase/functions/send-mail/index.test.mjs
import { createHash, timingSafeEqual } from "node:crypto";

type Socket = { readable: ReadableStream<Uint8Array>; writable: WritableStream<Uint8Array>; close(): void };
type Order = { user: string; password: string; to: string; mail: string };
type Env = (name: string) => string | undefined;

const GMAIL = { hostname: "smtp.gmail.com", port: 465 }; // Supabase blocks ports 25 and 587, but not 465
const TIME_LIMIT = 25_000; // shorter than the wait in backend/app/services/mailbox.py, so the backend always hears the answer
const MAX_MAIL = 1_000_000; // our mails are short texts
const ADDRESS = /^[!-;=?A-~]+@[!-;=?A-~]+$/; // no space, no < or > and no new line, so an address can't hold another command

/** Gmail said no. */
class Refused extends Error {
  temporary: boolean;
  constructor(step: string, code: string) {
    super(`${step} ${code}`);
    this.temporary = code.startsWith("4"); // 4.. means: try again later. 5.. means: never
  }
}

function hash(text: string) {
  return createHash("sha256").update(text).digest();
}

function fromOurBackend(key: string, env: Env): boolean {
  const ours = [...Object.values(JSON.parse(env("SUPABASE_SECRET_KEYS") || "{}")), env("SUPABASE_SERVICE_ROLE_KEY")];
  return ours.some((one) => typeof one === "string" && one !== "" && timingSafeEqual(hash(one), hash(key)));
}

function isOrder(order: Order): boolean {
  return [order?.user, order?.to].every((address) => typeof address === "string" && ADDRESS.test(address)) &&
    typeof order.password === "string" && order.password !== "" &&
    typeof order.mail === "string" && order.mail !== "" && order.mail.length <= MAX_MAIL;
}

/** Talks to Gmail line by line, and stops at the first answer that is not the good one. */
async function talk(socket: Socket, { user, password, to, mail }: Order, whenGiven: () => void): Promise<void> {
  const reader = socket.readable.getReader();
  const writer = socket.writable.getWriter();
  const decoder = new TextDecoder();
  let heard = "";

  async function answer(): Promise<string> {
    for (;;) {
      const last = /^(\d{3})(?: .*)?\r\n/m.exec(heard); // an answer can have more lines. Only the last one has no "-" after the number
      if (last) {
        heard = heard.slice(last.index + last[0].length);
        return last[1];
      }
      const { value, done } = await reader.read();
      if (done) throw new Error("closed");
      heard += decoder.decode(value, { stream: true });
    }
  }

  async function say(step: string, line: string, good: string): Promise<void> {
    if (line) await writer.write(new TextEncoder().encode(`${line}\r\n`));
    const code = await answer();
    if (code !== good) throw new Refused(step, code);
  }

  await say("hello", "", "220"); // Gmail speaks first
  await say("hello", "EHLO event-partner", "250");
  await say("login", `AUTH PLAIN ${btoa(`\0${user}\0${password}`)}`, "235");
  await say("sender", `MAIL FROM:<${user}>`, "250");
  await say("receiver", `RCPT TO:<${to}>`, "250");
  await say("mail", "DATA", "354");
  whenGiven();
  const text = mail.trimEnd().replace(/\r?\n/g, "\r\n").replace(/^\./gm, ".."); // a line with only a dot ends the mail
  await say("mail", `${text}\r\n.`, "250");
  await writer.write(new TextEncoder().encode("QUIT\r\n")).catch(() => {});
}

/** 200: Gmail took the mail. 503: it was not sent, and it can work later. 502: trying again does not help. */
export async function handle(request: Request, connect: () => Promise<Socket>, env: Env, timeLimit = TIME_LIMIT): Promise<Response> {
  if (request.method !== "POST") return Response.json({ error: "only POST" }, { status: 405 });
  if (!fromOurBackend(request.headers.get("apikey") ?? "", env)) return Response.json({ error: "wrong key" }, { status: 401 });
  const order: Order = await request.json().catch(() => null);
  if (!isOrder(order)) return Response.json({ error: "bad request" }, { status: 400 });

  let given = false; // Gmail has the whole mail. If its answer gets lost now, we don't try again, or they could get it twice
  let timer: ReturnType<typeof setTimeout> | undefined;
  const socket = connect();
  try {
    await Promise.race([
      socket.then((open) => talk(open, order, () => { given = true; })),
      new Promise((_, reject) => { timer = setTimeout(() => reject(new Error("too slow")), timeLimit); }),
    ]);
    return Response.json({ ok: true });
  } catch (error) {
    const refused = error instanceof Refused;
    const reason = refused ? error.message : given ? "no answer" : "no connection";
    const later = refused ? error.temporary : !given;
    console.warn(`mail not sent: ${reason}`);
    return Response.json({ error: reason }, { status: later ? 503 : 502 });
  } finally {
    clearTimeout(timer);
    socket.then((open) => open.close()).catch(() => {}); // maybe it is closed already
  }
}

// deno-lint-ignore no-explicit-any
const deno = (globalThis as any).Deno; // the tests run in Node, where it does not exist
deno?.serve((request: Request) => handle(request, () => deno.connectTls(GMAIL), (name) => deno.env.get(name)));
