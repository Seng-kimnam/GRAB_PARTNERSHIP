# Messenger and email intake (D-66)

Organizers can send a proposal by Telegram, Facebook Messenger or email. All three go into the same tables, so staff see one inbox in the portal. Messenger and email stay off until their keys are in Render.

## How it works
1. Each channel gets a message. Messenger calls `POST /api/v1/webhooks/messenger`. Email is read from the mailbox every 30 seconds (`POST /api/v1/internal/poll-email`, or `scripts/poll_email.py` on your computer).
2. The channel finds or makes the organizer: `organizers.channel` is `messenger` or `email`, with `fb_psid` or `email`. `channel_updates` stops the same message twice.
3. The shared step `backend/app/channels/intake.py` does the same as Telegram: check the PDF and the daily limits, save it in R2, add a `proposal_files` row, queue one `read_proposal` job, and reply "Reading your proposal".
4. **Messenger uses the Telegram steps and buttons (D-69).** `channels/messenger_flow.py` turns each message or tap into Telegram's format, and `bot/handlers.py` does the rest. A PDF can come before the contact details. "I want to send my pdf" always works, also after a staff message (D-71).
   - Up to 13 buttons are chips above the keyboard. They go away with the next message. Confirm and Edit are chips too, and any text shows the summary again with new ones (D-73). The offer buttons are on a card, so they stay in the chat. A card holds 3 buttons. Meta sends us a tap on a card only with `messaging_postbacks`.
   - A label has at most 20 characters. A longer one gets a number, and the full label is in the text.
   - Facebook can't remove a button, so every tap is checked: is it their offer, and is it still open? The database checks it again.
   - The name on Facebook is saved in `organizers.channel_name`. Staff see it until the person types their contact name.
5. **Email has no buttons.** After the AI read, `bot/after_read.py` goes to `channels/after_read.py`, then `channels/conversation.py`:
   - It asks for name, organization and phone, in one message.
   - It asks for the missing details as a numbered list. The answers are read by the same code as Telegram (`bot/parse_answers.py`).
   - It shows the summary. **YES** sends it to Grab with the database function `confirm_channel_draft`. **NO** cancels it, also before all details are there.
   - A new PDF while a proposal is open gets the open question again. Maybe they never saw it.
   - **ACCEPT** accepts our offer, if it is the only open one. An answer to "Ask for info" goes to the request. Both get a reply (D-84). A counter in words goes to staff.
   - A reply also holds our older mail, a signature and sometimes a logo. `services/mailbox.py` takes only the new text. The answer belongs to the open proposal of that **email address**. The reply keeps the subject, so it stays in the same mail thread.
6. Staff decisions, offers, questions, reminders and portal chat replies go out on the same channel, through `channels/outbox.py`.
7. After a request is sent, the bot says one time that staff will get back to them. Then every new message goes to staff in the portal chat, and the bot is silent (D-76). A plain thank you does not wait for a reply (D-75). On Messenger, the menu and "I want to send a PDF" still work.
   - **When Messenger uses AI (D-68):** `AI_GATEWAY_API_KEY` and `AI_GATEWAY_MODEL` are set, the message has a "?" or starts like a question ("how", "can", "what"), it is in English, and staff are not talking with them now. While a draft is open, it must end with "?". Before a request is sent, a text of 3 or more words that is not a question also goes to the AI (D-70). If no saved answer fits, that text gets the menu, not staff. Under the summary, a typed change like "It's 3000 people" also goes to the AI (D-72). Private and status questions are answered without AI. The code is `channels/questions.py`. Email never uses AI.
8. In the portal, Chat has a chip for each channel with the number (All, Telegram, Messenger, Email), a search box, and the channel on each conversation (`frontend/components/ChannelTabs.tsx`). `GET /conversations` sends `channel`.

Every reply is saved in `messages` first, then sent (rule 6).

`confirm_channel_draft` is new in `004_channels.sql`. I ran all three migrations on an empty local Postgres 16: it makes the request, a second YES is refused, and the browser roles cannot call it.

## Files
| File | What it does |
|---|---|
| `db/migrations/004_channels.sql` | New columns and the `channel_updates` table. Applied on the live database on 28 December 2026 |
| `db/migrations/005_messenger_buttons.sql` | `channel_name`, and the offer functions also take a Messenger organizer. Applied on the live database on 28 December 2026 |
| `backend/app/services/messenger.py` | Checks Meta's signature, sends a text or buttons, gets the name, downloads a file (Meta hosts only) |
| `backend/app/services/mailbox.py` | Reads new mail (IMAP), reads the PDF, gives our reply to Gmail |
| `supabase/functions/send-mail/` | Gives our reply to Gmail for the live app, because Render blocks the mail ports |
| `backend/app/channels/` | The shared intake step, the two flows, the outbox, the after-read texts |
| `backend/app/api/v1/channels.py` | The webhook and the email poll routes |
| `backend/tests/test_channels.py`, `test_messenger_buttons.py`, `test_email_replies.py`, `test_email_auto_reply.py` | Tests with fake payloads |

## Your setup steps (you do these yourself)
Use made-up proposals only. The page and the mailbox must not say they are Grab: this is a student project, not an official Grab product.

### A. Test database
1. Make a test Supabase project (or a Supabase branch). **Do not use the live project.**
2. Run `001_init.sql`, `002_ai_rules.sql`, `003_fact_check.sql`, `004_channels.sql`, then `005_messenger_buttons.sql` in its SQL editor.
3. Put its URL and secret key in `backend/.env`.

### B. Facebook page and Meta app
1. On Facebook, make a page, for example "Event Partner (student project)".
2. Go to developers.facebook.com > My Apps > Create app. Pick a business app, then add the **Messenger** product.
3. In Messenger > API settings, connect your page and make a **page access token**. Put it in `MESSENGER_PAGE_TOKEN`.
4. In App settings > Basic, copy the **App secret** into `MESSENGER_APP_SECRET`.
5. Make a verify token with `openssl rand -hex 24`. Put it in `MESSENGER_VERIFY_TOKEN`.
6. Start the backend: `cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000`.
7. Open a tunnel to it: `ngrok http 8000` (or `cloudflared tunnel --url http://localhost:8000`). Copy the https address.
8. In Messenger > Webhooks, set the callback URL to `https://<tunnel address>/api/v1/webhooks/messenger` and the same verify token. Subscribe the page to **messages** and **messaging_postbacks**. Without the second one, taps on Confirm and Accept never reach us.
9. Keep the app in development mode. Then only people with a role on the app can message the page. Add teammates under App roles > Testers.
10. Send the page a made-up PDF. You get "Thank you! Reading your proposal…".

The tunnel address changes each time you start ngrok. Then change the callback URL again.

### C. Email
1. Make a new Gmail account only for proposals.
2. Turn on 2-Step Verification, then make an **App password**. Never use the normal password.
3. Put the address in `EMAIL_ADDRESS` and the app password in `EMAIL_PASSWORD`. If Gmail shows an IMAP setting, turn it on.
4. Run `cd backend && .venv/bin/python -m scripts.poll_email --from YOUR-OTHER-ADDRESS`. It reads only mail from that address, from 2 minutes ago on. It does not matter if you opened the mail in Gmail already. Older mails are not opened and stay unread. Without `--from` it answers everyone who writes from then on. Use `--all` (unread mail of the last 2 days) only for a mailbox that is just for proposals.
5. From another address, send a mail with a made-up PDF. The reply comes in the same mail thread within a minute.

### D. Sending the replies
**Gmail sends every reply itself**, from the proposals address. So you also find them in its Sent folder. There is no other mail service (D-83).
- **On your computer** the backend asks Gmail itself. There is nothing to set up.
- **On Render** the mail ports are blocked. So with `ENVIRONMENT=production` the backend gives the mail to a small function in our Supabase project, `supabase/functions/send-mail`, and that gives it to Gmail. It has no settings: the login comes with each mail, and only our Supabase secret key opens it. It saves nothing.

To put the function live, or a change in it: `npx supabase login`, then `npx supabase functions deploy send-mail`, and choose the live project. Nothing does this by itself. Keep `verify_jwt = false` in `supabase/config.toml`: the function checks the key itself.

A free Gmail account sends at most 500 mails a day.

**The chat says "Not sent"?** Look for `channel send failed` in the Render logs:

| It says | What to do |
|---|---|
| `404` | The function is not live. Deploy it |
| `401, wrong key` | `SUPABASE_SECRET_KEY` in Render is not a key of this Supabase project |
| `502, login 535` | Gmail refused the login. Make a new app password and put it in `EMAIL_PASSWORD` |
| `502, mail 550` | Gmail's limit for today, or Gmail refused this text |
| `503` | A short problem. The same mail goes out again after 2 minutes, at most 3 times |

The poll does not answer auto-replies or mailing lists, and it does not answer mail where Gmail says the sender may be fake. One address gets at most 30 replies in 24 hours, so a robot can't keep us busy. After that its mail goes to staff.

### E. The live app
1. Run `003_fact_check.sql`, `004_channels.sql` and `005_messenger_buttons.sql` before the new backend goes online. `004` and `005` need the ones before them.
2. Put the function live (part D). Then put the Messenger and email keys in Render. An empty key keeps that channel off.
3. In the Meta app, the callback URL is `https://api.event-partner.workers.dev/api/v1/webhooks/messenger`.
4. For email, also run the second timer in `db/migrations/cron.sql.example`.

**The live poll answers every unread mail of the last 2 days**, or only mail from `EMAIL_ALLOWED_SENDERS` if it is set (for example `a@example.com,b@example.com`). Other new mail is marked as read, with no reply and nothing saved. Older mail is never opened. Use a new Gmail account that is only for proposals, never your own.

With `EMAIL_ALLOWED_SENDERS` set, these senders also get an answer when (D-82):
- somebody opened the mail in Gmail first, up to 1 hour after it came
- Gmail put the mail in Spam. The bot moves it to the inbox, but only if Gmail says the sender is real (DMARC)

**No answer to an email?** Stop `scripts/poll_email.py` on every computer first: it reads the same mailbox and saves in the database of that computer. Then look for `email:` in the Render logs. Each mail has one line with what happened, for example `email: reading`, `email: skipped` (a robot or a login code) or `email: not_trusted`.

## Phases
| Phase | What | When |
|---|---|---|
| 1 (done) | Intake, plain text replies, no duplicates, staff chat replies go back | Done |
| 2 (done) | Contact and missing details, summary, YES or NO, decisions sent back on the same channel | Done |
| 3 | Instagram DMs (they use the same Meta webhook as Messenger, so it is a small step). Email only: a counter is a chat message to staff. On Messenger it is a button | Only if the Telegram path works first. Feature freeze is Wed 6 Jan |
| 4 | Meta App Review for the public, Gmail push instead of polling, deploy behind the Cloudflare address | After 9 Jan |

## Owners
This branch touches FS3 files (`bot/after_read.py`, `bot/messages.py`) and FS1 files (`services/jobs.py`, `services/supabase.py`, the new migration). Ask each owner to check their part.
