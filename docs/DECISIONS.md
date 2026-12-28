# Decisions

The newest is at the top. When something changes, add a new line. Do not edit old lines; write "replaces D-xx".

| ID | Date | Decision | Why |
|---|---|---|---|
| D-84 | 28 Dec 2026 | By email, ACCEPT accepts the only open offer, and the reply to "Ask for info" counts as the answer. Both get a reply. NO cancels an open proposal at any step, YES also works after a staff message, and a new PDF gets our open question again. One address gets at most 30 replies in 24 hours | Email has no buttons. Someone who wrote "accept" or answered our question got no reply, and the request could close after 7 days. The limit stops two robots that answer each other |
| D-83 | 28 Dec 2026 | Gmail sends our emails itself. The live app gives each one to a small function in our Supabase project, `supabase/functions/send-mail`. Brevo is gone. After a short problem the same email goes out again a few minutes later | Brevo said yes to every email and then dropped it: "Your sending platform is currently disabled". Since 11 December it delivered 1 email. The chat said they were sent, but nobody got them. Render blocks the mail ports, and Supabase does not block port 465 |
| D-82 | 28 Dec 2026 | The live email poll reads only mail of the last 2 days. Senders in `EMAIL_ALLOWED_SENDERS` also get an answer if the mail was opened in the last hour, or if Gmail put it in Spam and says the sender is real. A login code gets no answer. A mail that breaks is tried 3 times. When Gemini is busy (503), the PDF read asks again after a few seconds | A test mail was opened by another program, one was in Spam, and the bot answered old login codes. Three busy moments in a row lost a good PDF |
| D-81 | 28 Dec 2026 | `/clear` on Telegram deletes the messages of the last 47 hours in that chat, then shows the menu. It keeps messages about an open offer or question. The portal keeps everything | Telegram does not let a bot delete older messages. Staff must not lose the history |
| D-80 | 28 Dec 2026 | The backend talks to Supabase with HTTP/1.1, not HTTP/2. If the bot still fails on a message or a tap, it says `TRY_AGAIN` | With HTTP/2 all requests shared one connection. When Supabase closed it, saving failed, a PDF was lost and the organizer got no reply |
| D-79 | 28 Dec 2026 | After Confirm the bot says one time that our staff will get back to them. After that a typed message goes to staff with no reply, no AI and no `TEAM_BUSY`, while a request is not declined or closed. The menu, buttons, a new PDF, and one question after a tap on "Ask a question" still work. Decisions, offers and reminders still go out | The bot answered every message again and again, while real people should talk from here |
| D-78 | 28 Dec 2026 | The chat shows which proposals it is about: name, code, status, a link and the PDF. The chat list shows the newest one, and search finds it | Two chats can have the same person's name. Staff had to go to Requests to find the proposal |
| D-77 | 28 Dec 2026 | Only a reviewer can approve, counter, keep an offer, ask for info, decline or write a draft for them. An admin can read every request, and changes the budget, scoring, bot answers and staff. Both can reply in the chat | The person who sets the budget does not spend it |
| D-76 | 28 Dec 2026 | Messenger and email: after Confirm the bot says one time that staff will get back to them. After that a typed message goes to staff with no reply, no saved answer and no `TEAM_BUSY`. Decisions, offers and reminders still go out. On Messenger, the menu and asking to send a PDF still work, and a new PDF starts a new proposal. A clear yes in other words, like "Yes, it is correct", is the same as YES | The bot answered every message again and again, while real people should talk from here |
| D-75 | 28 Dec 2026 | After a request is sent, an email that is only a thank you gets no reply, and the chat is not marked as waiting. Staff still see it. If we wait for their answer to a question or an offer, it goes to staff as before | "Thank you" got "Thank you! Our team will reply here soon." back, and staff had nothing to reply to |
| D-74 | 28 Dec 2026 | The request page warns staff when exactly the same PDF is in another request, from any organizer, with a link to it. It hides no button, changes no score and declines nothing. The organizer is not told | One person can send the same PDF by Messenger and by email, and that makes two requests. Two staff could decide on the same event |
| D-73 | 28 Dec 2026 | On Messenger, Confirm and Edit are chips above the keyboard, not buttons on a card. Offer buttons stay on a card, because the answer can come days later | A tap on a card reaches us only if the page is subscribed to `messaging_postbacks`. A tap on a chip comes as a normal message, so sending a proposal always works |
| D-72 | 28 Dec 2026 | On Telegram and Messenger, people can type a change under the summary, like "It's 3000 people". AI (`backend/app/ai/read_change.py`, through `gateway.py`) says which detail and copies the new value from the message. Code checks that the value is really in the message, checks it like after Edit, and shows the summary again. AI gets the message and the event details, never the contact details. It never writes a reply and never confirms. If it is not clear, the bot says to tap Edit or Confirm. Email has no AI | The bot showed the same summary again and ignored the change. Nothing goes to staff before the organizer checks it and confirms |
| D-71 | 28 Dec 2026 | A text like "I want to send my pdf" always lets them upload, by fixed rules and without AI, also in the quiet time after a staff message. If we already have a PDF, the bot says so: still reading, waiting for Confirm, or sent, with its status and "Upload another file". Exactly the same PDF as a request that is not declined or closed is not read again. On Messenger the PDF can come before the contact details | After a staff message the bot was quiet, so people who wanted to send a proposal waited for staff. One PDF was read twice |
| D-70 | 28 Dec 2026 | The bot understands casual greetings and thanks ("wassup", "hiii", "thx") by fixed rules, on Telegram and Messenger. On Messenger, before a request is sent, a text of 3 or more words without a "?" is also matched with the saved answers. If nothing fits, they get the menu | People do not write perfect questions in Messenger. Staff should not get small talk. The AI still only chooses a saved answer |
| D-69 | 28 Dec 2026 | Messenger has the same buttons as Telegram, and a tap runs the same code. Staff see the name on Facebook until the person types a contact name. Email stays without buttons, and only the new text of a reply counts as the answer. In the portal chat the bot is light green, staff are solid green, and the channels show their real logos (`simple-icons`) | One way to answer an offer is easier to test than two. Two Messenger people both have no Telegram chat, so the organizer id is checked, in the code and in the database (005). Gmail adds the old mail under "YES", so the YES was not understood |
| D-68 | 28 Dec 2026 | Typed questions on Telegram and Messenger use one AI door, the Vercel AI Gateway (`backend/app/ai/gateway.py`), with `AI_GATEWAY_API_KEY` and `AI_GATEWAY_MODEL`. AI still only picks a saved answer. Over the rate limit it waits 5, 15 and 40 seconds, then the question counts as unknown. On Messenger a question with no saved answer goes to staff. Email has no AI. The PDF read, the advice, the online check and the drafts do not change. Replaces D-65 | One key for the chat. The gateway allows about 5 requests a minute |
| D-67 | 28 Dec 2026 | In the portal chat every message shows its sender: the organizer, Bot, or Staff with the name. Staff reply in a box under the chat. One reply also answers the plain messages before it. A message that did not arrive says “Not sent” | Bot and staff messages looked the same, and staff could not answer from the portal |
| D-66 | 28 Dec 2026 | Organizers can also send a proposal by Facebook Messenger or email. Each channel uses one shared intake step (`backend/app/channels/intake.py`), so the PDF, the limits, the AI read and the history are the same as Telegram. Migration `004_channels.sql` adds `organizers.channel`, `fb_psid`, `email` and the `channel_updates` table. Local only for now: intake, contact and missing details, YES to confirm (`confirm_channel_draft`), and staff answers back on the same channel, as plain text. Email replies go through Brevo, because Render blocks mail ports. The portal chat has a chip for each channel (All, Telegram, Messenger, Email) and a search (`docs/CHANNELS.md`) | Grab gets requests by email and Facebook too, not only Telegram. One inbox for staff |
| D-65 | 28 Dec 2026 | Qwen 4 35B chooses the saved answer for a typed question, not Gemini. While we test it uses the free Vercel plan (`AI_GATEWAY_API_KEY`). Without that key, as on Render, it uses OpenRouter. Gemini still reads the PDF | On our 53 made-up messages both got 39 of 40 normal ones and 12 or 13 of 13 tricks. Qwen answers in about 1 second and costs about $0.03 for 1,000 messages. The free Gemini requests stay free for PDFs |
| D-64 | 28 Dec 2026 | One organizer can send the bot 20 messages or taps a minute while we test, 5 later. Over it, the bot says to wait, once. The number is in one place: `organizer_messages_per_minute` in `backend/app/config.py`, or `ORGANIZER_MESSAGES_PER_MINUTE` in Render | One person can’t use up the free Gemini plan or block the bot for others |
| D-63 | 27 Dec 2026 | People reach the backend only through a free address on Cloudflare, https://api.event-partner.workers.dev. A small program there, `cloudflare/worker.js`, adds a secret header to every request. Without it the backend answers 403, so the onrender.com address is closed. The portal stays on Vercel | It hides the backend and costs nothing. A domain of our own can be added later |
| D-62 | 26 Dec 2026 | Online check: after Confirm, a job searches the web for the event and the organization with Tavily (free plan, no card). Gemini picks the results that match. Staff see links, or "We couldn't find this online". It is only information: it never changes the score, hides a button or declines a request | Nothing in the app checked if a proposal is real. Google Search through Gemini needs billing, and we use the free plan |
| D-61 | 26 Dec 2026 | No minimum number of people, and no 50% count. Three rules stay, only as warnings: 4 weeks, any of the 25 provinces and cities, a type on our list. Staff still see the number of people. Replaces D-49 | One number does not fit every event: a good conference can have fewer than 500 people. Nobody can check the 50% before the event |
| D-60 | 26 Dec 2026 | The made-up test PDFs and their answers are saved in Git, in `samples/`. Real events are not | Everyone tests with the same files |
| D-59 | 25 Dec 2026 | Portal forms use `react-hook-form`, `zod` and Next.js Server Actions, as written in `frontend/AGENTS.md` | FS2's choice for the portal |
| D-58 | 25 Dec 2026 | An admin cannot turn off or demote their own account | So there is always at least one admin |
| D-57 | 25 Dec 2026 | Testing: a model that is free on Vercel AI Gateway first (`AI_GATEWAY_API_KEY`). If not, the free Gemini key for Gemini, and OpenRouter for Jev, Gemma and other small models. The deployed app uses only the Gemini key and OpenRouter. Completes D-23 and D-39 | The lowest cost while we test |
| D-56 | 24 Dec 2026 | Test: made-up PDFs only. Two people decide each PDF before they see Jev's answer. Targets: 90% of details correct, and Jev agrees with them on 8 of 10 | Without this we can't say that the AI is good |
| D-55 | 24 Dec 2026 | AI writes a draft only when staff tap "Write a draft", for Ask for info or a counter offer. Staff type the amount. Completes D-42 | No calls for a decision that staff don't choose |
| D-54 | 24 Dec 2026 | Single events only. A long deal gets a polite no. A PDF that can't be read 3 times does not count in the limits | One simple flow. Fair to the organizer |
| D-53 | 24 Dec 2026 | At most 3 reasons: rules and budget first, then risks from 50%, then what is good. No percentages. Under 50% staff see "AI is not sure" | The most important comes first |
| D-52 | 24 Dec 2026 | Jev picks one of four suggestions and answers five risk questions. Nothing is hidden, also with a missed rule, over the budget or with a brand risk. Replaces D-40 | Staff see everything and decide |
| D-51 | 24 Dec 2026 | Approving over the budget left stays stopped. The button stays and says "Not enough budget. Send a counter offer." | Money can't be spent twice |
| D-50 | 24 Dec 2026 | Another ride app as a sponsor is not a rule any more. Staff only see its name. The event type is the new rule | Staff judge it themselves |
| D-49 | 24 Dec 2026 | Four rules, only as warnings: 4 weeks, 500 people after counting 50%, any of the 25 provinces and cities, a type on our list. Replaces the rules in D-44, the weights stay | Grab can expect to reach at most half of the people |
| D-48 | 24 Dec 2026 | The score uses the main audience, ages, parking, reach and ride estimates, and what Grab gets. A detail that is not in the PDF gives 0. Replaces D-41 | The old points gave almost every event 54 to 87. An event with 80 people got 60 |
| D-47 | 24 Dec 2026 | If time is short, leave out first: AI draft question, then dashboard, staff page and archive, then reminders, then advice | The main flow must always work |
| D-46 | 24 Dec 2026 | GitHub Projects is the board. FS1 puts the backend online, FS2 the portal, AI2 leads user tests | One owner for each job |
| D-45 | 24 Dec 2026 | 20 typed questions a day per organizer. After that no AI, the bot offers Ask Grab | Protects the free Gemini plan |
| D-44 | 24 Dec 2026 | Score weights: audience 30, mobility 25, value 20, brand 25. Must pass: 4 weeks, 500 people, service area, no rival ride app | The same rules for every request. A missed rule never declines it |
| D-43 | 24 Dec 2026 | English only | One language to write and test |
| D-42 | 24 Dec 2026 | Before Confirm, the bot sends fixed texts only. After Confirm, AI can write a draft, and staff check and send it | AI must not promise something Grab did not agree to |
| D-41 | 24 Dec 2026 | The score uses the starting points from the prototype, in the test and in the app | Both must give the same score. Check again after the 20-PDF test |
| D-40 | 24 Dec 2026 | Jev can suggest approve, counter offer, ask for info or decline, never an amount. Code hides a suggestion that breaks a rule | Staff always decide |
| D-39 | 24 Dec 2026 | Jev gives the advice, through OpenRouter. LangGraph runs the steps. Replaces Gemini 3.8 Flash in D-05 | Jev gives choices, not text, so it cannot invent reasons |
| D-38 | 24 Dec 2026 | Telegram updates and finished jobs are deleted after 30 days. Requests are kept | Keeps the free database small |
| D-37 | 24 Dec 2026 | Each request keeps a copy of the contact details | Old requests stay correct |
| D-36 | 24 Dec 2026 | A package with no price: the bot asks for it before Confirm | AI never guesses |
| D-35 | 24 Dec 2026 | A new Supabase project and one clean `001_init.sql` | No old data to move, no old keys |
| D-34 | 24 Dec 2026 | The bot refuses rides, off-topic, private questions and "will you approve?" with fixed texts | Staff are not disturbed, and the bot never promises |
| D-33 | 24 Dec 2026 | An offer typed in the chat goes to the request and the chat by itself | Nobody has to tap Ask Grab |
| D-32 | 24 Dec 2026 | Portal uses Tailwind and shadcn/ui, with a light and dark theme, on every screen size | Ready parts are faster, and AI tools know them well |
| D-31 | 24 Dec 2026 | Portal design rules live in `frontend/AGENTS.md`. Main colour is `#4FAE5A` with white text | Every page looks the same, whoever builds it |
| D-30 | 24 Dec 2026 | Staff can approve the organizer’s counter. The organizer confirms the amount first | Nobody has to accept twice |
| D-29 | 24 Dec 2026 | The staff portal lives in `frontend/`, and the bot has its own folder | Clear pair with `backend/`. Fewer people change the same files |
| D-28 | 24 Dec 2026 | Budget rules live in database functions | Two people can never spend the same money |
| D-27 | 24 Dec 2026 | New repo and new database, built only from the final flow | Old code and tables had removed ideas |
| D-26 | 24 Dec 2026 | Portal reads data only through FastAPI. Tables are closed with RLS | One place to protect |
| D-25 | 24 Dec 2026 | No short PDF links and no `initData` check | Backend checks sign-in. No Mini App |
| D-24 | 23 Dec 2026 | Leaving in the middle keeps the proposal | Found while testing the prototype |
| D-23 | 23 Dec 2026 | Free Gemini plan, made-up proposals only | Google can use free plan content |
| D-22 | 23 Dec 2026 | Two storage classes, moved automatically after 30 days | Cheaper for old files |
| D-21 | 23 Dec 2026 | Money counts in the month of approval | Budget is monthly |
| D-20 | 23 Dec 2026 | One person can approve any amount | Fast and simple |
| D-19 | 23 Dec 2026 | Stuck requests get reminders or close by themselves | Nothing waits forever |
| D-18 | 23 Dec 2026 | The 7 days of an offer start at delivery | Fair to the organizer |
| D-17 | 23 Dec 2026 | A sent offer can't be changed | Organizers can trust Grab's word |
| D-16 | 23 Dec 2026 | Approve is never editable. Any change is a counter offer | No confusion |
| D-15 | 23 Dec 2026 | Staff choose a package inside Approve | Proposals often have Gold, Silver, Bronze |
| D-14 | 23 Dec 2026 | Support without money is allowed | Some events need only promo codes |
| D-13 | 23 Dec 2026 | Only the organizer corrects the amount | Staff never change the request |
| D-12 | 23 Dec 2026 | Staff decline needs a reason. Organizer decline does not | |
| D-11 | 23 Dec 2026 | Low scores go to the bottom, never declined automatically | Good events are not lost |
| D-10 | 23 Dec 2026 | Each decision shows who made it. No "Handled by" | Less to build |
| D-09 | 23 Dec 2026 | Questions: Gemini chooses from saved answers, or offers to ask Grab | No made-up answers |
| D-08 | 23 Dec 2026 | Proposal check is yes or no, in the same AI read | No extra cost |
| D-07 | 23 Dec 2026 | 3 proposals a day. Stop after 3 wrong files | Lower AI cost |
| D-06 | 23 Dec 2026 | Contact and missing details are asked in one message | Fewer messages |
| D-05 | 23 Dec 2026 | Gemini 3.5 Flash-Lite reads, 3.8 Flash advises | |
| D-04 | Dec 2026 | Chat history is in the portal. The Telegram group is alerts only | |
| D-03 | Dec 2026 | English only | |
| D-02 | Dec 2026 | No free kit | |
| D-01 | Dec 2026 | Agreements are handled by Grab outside this system | |

## Open
| Question | Owner | Until then |
|---|---|---|
| Are Jev's answers steady? Run about 20 PDFs twice | AI2 | Show the advice, staff decide |
| Are the starting points good? Compare the order with two people | FS1, AI2 | Use the points in `backend/app/services/scoring.py` |
| The final logo | Team | Use `frontend/public/logo.svg` |
| Who leads the board, the user tests and the pitch? | Team | Suggestions are in `TASKS.md` |
