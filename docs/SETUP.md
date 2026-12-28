# Setup

FS1 does steps 1 to 5, and later step 9. FS2 puts the portal online in step 6. Then everyone does step 6 or 7 on their own computer.

## 1. Repo
- Push these files to `main`.
- In GitHub settings, protect `main`: a pull request, one approval and passing checks before merging.

## 2. Supabase (new project)
1. Create a project. Choose a region close to Cambodia, such as Singapore.
2. SQL Editor: run `001_init.sql` **once**, then `002_ai_rules.sql` **once**. Both are in `db/migrations/`. If you already ran 001, run only 002. When `003_fact_check.sql` is merged, run it **once** too, before the new backend goes online. Then run `check_rls.sql`. The result must be empty.
3. Authentication: turn off public sign-up. Create one user for each staff member.
4. Add those users to `staff`:
   ```sql
   insert into public.staff (user_id, email, display_name, role) values ('<user id>', 'dara@example.com', 'Dara', 'admin');
   ```
5. Copy the project URL, the **publishable** key and the **secret** key.

## 3. Telegram
1. BotFather: use `/revoke` on @event_partner_bot to get a new token, or make a separate bot for testing.
2. Make the staff group, add the bot, and copy the group id. It starts with `-100`.
3. After the bot token is in `.env`, run `.venv/bin/python -m app.bot.setup_menu` once in `backend/`. It turns on the Menu button next to the text box. Run it again for a new bot. The live server does it by itself each time it starts.

## 4. Cloudflare R2, Gemini, OpenRouter and Tavily
- R2: one **private** bucket. Make a key that can only read and write this bucket. Add one lifecycle rule: after 30 days, move to Infrequent Access.
- Gemini: a new key on the free plan. Do not add billing.
- OpenRouter (for Jev): make a key only for this app, set a small spending limit, and turn off providers that train on data in the privacy settings.
- Tavily (for the online check): a free account at https://app.tavily.com. Do not add a card. The key is `TAVILY_API_KEY`.

## 5. Render
Make a web service from `backend/`.
- Build: `pip install -r requirements.txt`
- Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Add every name from `backend/.env.example` with its real value.

Then tell Telegram where the bot is:
```bash
curl "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/setWebhook" \
  -d "url=https://YOUR-APP.onrender.com/api/v1/webhooks/telegram" \
  -d "secret_token=$TELEGRAM_WEBHOOK_SECRET"
```
Last, follow `db/migrations/cron.sql.example` for the timer. Without it no PDF is read. Wait two minutes, then check in the SQL Editor that the newest `status_code` in `net._http_response` is 200. If an older timer calls another address, turn it off with `cron.unschedule`.

## 6. Frontend on your computer
```bash
cd frontend
npm ci
cp .env.example .env.local   # then fill it in
npm run dev
```
Open http://localhost:3000 and sign in with a staff account. Open http://localhost:3000/design to see every design part. That page does not need a sign-in.

To put it online: import the repo in Vercel, choose `frontend` as the root folder, and add the three names from `.env.example`. Then set `FRONTEND_URL` in Render to the Vercel address.

## 7. Backend on your computer
```bash
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env         # then fill it in
.venv/bin/pytest             # 29 tests pass
.venv/bin/uvicorn app.main:app --reload
```
Open http://localhost:8000/health. Make the two secrets with `openssl rand -hex 24`.

To check that R2, Supabase, Telegram, Gemini, OpenRouter and Render all work with your keys: `.venv/bin/python -m scripts.check_services`. It is free and never prints a key.

## 8. Test the database on your computer
```bash
cd db/tests && npm ci && npm test    # 92 checks pass
```

## 9. Hide the backend behind Cloudflare
People use `https://api.event-partner.workers.dev`. It is free and needs no domain. A small program there, `cloudflare/worker.js`, adds a secret header and passes every request to Render. Keep this order: the last step closes the Render address for everyone, also for Telegram.

1. **Cloudflare:** a Worker with the name `api`. The code is `cloudflare/worker.js` and the settings are in `cloudflare/wrangler.toml`. `ORIGIN_SECRET` is not in a file, only in Cloudflare. This step is done since 27 Dec 2026.
2. **Vercel:** `NEXT_PUBLIC_API_URL=https://api.event-partner.workers.dev/api/v1`, then deploy again.
3. **Telegram:** run `setWebhook` from step 5 again with `https://api.event-partner.workers.dev/api/v1/webhooks/telegram`. For the timer, `backend_url` in Supabase Vault is `https://api.event-partner.workers.dev`.
4. **The secret**, last. Do this in one go, because Cloudflare never shows a secret again:
   - Make a new one: `openssl rand -hex 24 | pbcopy`. On a Mac this copies it without showing it.
   - Cloudflare first: Workers & Pages, `api`, Settings, Variables and Secrets, Edit. Paste it as the value of `ORIGIN_SECRET` and press Deploy.
   - Then Render: Environment, `ORIGIN_SECRET` with the same value, and save.

Check that `https://YOUR-APP.onrender.com/health` says 403, `https://api.event-partner.workers.dev/health` says ok, and the bot answers. To open the Render address again, empty `ORIGIN_SECRET` in Render.

When you change something in `cloudflare/`, put it live with `cd cloudflare && npx wrangler deploy`. Nothing does this by itself. It keeps the secret.

Do not set a Health Check Path in Render. That check does not come through Cloudflare, so it gets 403 and every deploy fails.

## Which key goes where
| Key | Where |
|---|---|
| Supabase publishable key | `frontend/.env.local` and Vercel. It is safe to be seen |
| Supabase **secret** key, Telegram, R2, Gemini, OpenRouter, Vercel AI Gateway (`AI_GATEWAY_API_KEY`), Tavily, `CRON_SECRET` | `backend/.env` and Render. **Never** in `frontend/`, Git or a chat |
| `ORIGIN_SECRET` | The Cloudflare Worker `api` and Render. Empty on your computer |

## Share keys safely
Use a password manager. Never send keys in Telegram, in an AI chat or in Git.
