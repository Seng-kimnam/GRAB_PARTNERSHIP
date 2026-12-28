"use client";

import { ArrowLeft, MessageSquare, Search } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChannelBadge, ChannelTabs, CHANNELS, type Channel } from "@/components/ChannelTabs";
import { ChatProposals, type ChatProposal } from "@/components/ChatProposals";
import { Empty, Failed, Loading } from "@/components/PageState";
import { Message } from "@/components/Message";
import { PageTitle } from "@/components/PageTitle";
import { ReplyBox } from "@/components/ReplyBox";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, sendReply } from "@/lib/api";
import { day } from "@/lib/format";
import { cn } from "@/lib/utils";

// Change this to false when the conversation endpoints are ready.
const USE_SAMPLE_CHAT = false;
const POLL_INTERVAL = 5000;

type Conversation = {
  organizer_id: string;
  name: string | null;
  org: string | null; // empty until a Messenger or email organizer answers the contact question
  waiting: boolean;
  last: string;
  at: string;
  channel?: Channel; // older backends send nothing: that is Telegram
  requests?: ChatProposal[]; // the newest first
};

type ChatMessage = {
  id: number;
  sender: "organizer" | "staff" | "bot";
  who: string | null;
  kind: string;
  body: string;
  needs_reply: boolean;
  delivery: string;
  at: string;
};

const SAMPLE_CONVERSATIONS: Conversation[] = [
  {
    organizer_id: "2a000000-0000-0000-0000-000000000001",
    name: "Nary Sim",
    org: "Coast Live Events",
    waiting: true,
    last: "Can we add a booth near the main stage?",
    at: "2027-02-14T10:02:00+07:00",
    channel: "telegram",
    requests: [{ id: "7c1e0000-0000-0000-0000-000000000001", code: "R1001", name: "Coast Music Festival", status: "submitted" }],
  },
  {
    organizer_id: "2a000000-0000-0000-0000-000000000002",
    name: "Dara Sok",
    org: "Run Club KH",
    waiting: false,
    last: "Yes",
    at: "2027-02-13T16:40:00+07:00",
    channel: "messenger",
  },
  {
    organizer_id: "2a000000-0000-0000-0000-000000000003",
    name: "Malis Chan",
    org: "Kampot Food Fair",
    waiting: true,
    last: "Is a smaller package possible?",
    at: "2027-02-12T09:15:00+07:00",
    channel: "email",
  },
];

const SAMPLE_MESSAGES: ChatMessage[] = [
  {
    id: 5,
    sender: "organizer",
    who: "Nary",
    kind: "message",
    body: "Can we add a booth near the main stage?",
    needs_reply: true,
    delivery: "sent",
    at: "2027-02-14T10:02:00+07:00",
  },
];

function sortConversations(conversations: Conversation[]) {
  return [...conversations].sort((a, b) => {
    if (a.waiting !== b.waiting) return a.waiting ? -1 : 1;
    return new Date(b.at).getTime() - new Date(a.at).getTime();
  });
}

async function loadConversations() {
  if (USE_SAMPLE_CHAT) return SAMPLE_CONVERSATIONS;
  return api<Conversation[]>("/conversations");
}

async function loadMessages(organizerId: string) {
  if (USE_SAMPLE_CHAT) return SAMPLE_MESSAGES;
  return api<ChatMessage[]>(`/conversations/${encodeURIComponent(organizerId)}/messages`);
}

function channelOf(conversation: Conversation): Channel {
  return conversation.channel && conversation.channel in CHANNELS ? conversation.channel : "telegram";
}

function countByChannel(conversations: Conversation[]) {
  const counts = Object.fromEntries(Object.keys(CHANNELS).map((c) => [c, 0])) as Record<Channel, number>;
  for (const conversation of conversations) counts[channelOf(conversation)] += 1;
  return counts;
}

function matches(conversation: Conversation, query: string) {
  const words = query.trim().toLowerCase();
  if (!words) return true;
  const proposals = (conversation.requests ?? []).flatMap((proposal) => [proposal.name, proposal.code]);
  return [conversation.name, conversation.org, conversation.last, ...proposals].some((text) => (text ?? "").toLowerCase().includes(words));
}

function messageTime(value: string) {
  return new Date(value).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false });
}

function ConversationList({ conversations, selectedId, onSelect }: {
  conversations: Conversation[];
  selectedId?: string;
  onSelect: (id: string) => void;
}) {
  return (
    <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-2">
      {conversations.map((conversation) => (
        <button
          key={conversation.organizer_id}
          type="button"
          onClick={() => onSelect(conversation.organizer_id)}
          className={cn(
            "grid min-h-20 min-w-0 grid-cols-[minmax(0,1fr)] gap-1 rounded-lg border p-3 text-left transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
            selectedId === conversation.organizer_id && "border-primary bg-selected text-selected-foreground hover:bg-selected",
          )}
        >
          <span className="flex flex-wrap items-center gap-2 font-bold">
            <span className="min-w-0 truncate">{conversation.name}</span>
            {conversation.waiting && <span className="shrink-0 rounded-full bg-wait-soft px-2 py-0.5 text-xs text-wait">Waiting</span>}
          </span>
          <span className={cn("flex min-w-0 items-center gap-2 text-xs", selectedId === conversation.organizer_id ? "text-selected-foreground/80" : "text-muted-foreground")}>
            <ChannelBadge channel={channelOf(conversation)} className="text-inherit" />
            <span className="min-w-0 truncate">{[conversation.org, day(conversation.at)].filter(Boolean).join(" · ")}</span>
          </span>
          {conversation.requests?.[0] && (
            <span className="truncate text-sm font-semibold">
              {conversation.requests[0].name}, {conversation.requests[0].code}
              {conversation.requests.length > 1 && ` and ${conversation.requests.length - 1} more`}
            </span>
          )}
          <span className="truncate text-sm">{conversation.last}</span>
        </button>
      ))}
    </div>
  );
}

function ConversationView({ conversation, messages, loading, failed, onRetry, onBack, onSend }: {
  conversation?: Conversation;
  messages: ChatMessage[];
  loading: boolean;
  failed: boolean;
  onRetry: () => void;
  onBack: () => void;
  onSend: (body: string) => Promise<void>;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const lastId = messages.at(-1)?.id;

  // show the newest message when the chat opens and when a new one comes
  useEffect(() => {
    if (lastId !== undefined && scroller.current) scroller.current.scrollTop = scroller.current.scrollHeight;
  }, [lastId]);

  if (!conversation) {
    return <Empty><MessageSquare className="mx-auto mb-2 size-5" aria-hidden="true" />Choose a conversation to read the messages.</Empty>;
  }

  return (
    <section className="grid h-[75dvh] min-h-112 grid-rows-[auto_minmax(0,1fr)_auto] overflow-hidden rounded-lg border bg-card">
      <header className="grid min-w-0 gap-3 border-b p-4">
        <div className="flex min-w-0 items-center gap-3">
          <Button type="button" variant="ghost" size="icon" className="lg:hidden" onClick={onBack} aria-label="Back to conversations">
            <ArrowLeft aria-hidden="true" />
          </Button>
          <div className="min-w-0">
            <h2 className="truncate font-bold">{conversation.name}</h2>
            <p className="flex min-w-0 items-center gap-2 text-xs text-muted-foreground">
              {conversation.org && <span className="min-w-0 truncate">{conversation.org}</span>}
              <ChannelBadge channel={channelOf(conversation)} />
            </p>
          </div>
        </div>
        <ChatProposals key={conversation.organizer_id} proposals={conversation.requests ?? []} />
      </header>
      <div ref={scroller} className="min-h-0 overflow-y-auto p-4">
        {loading && <Loading />}
        {!loading && failed && <Failed onRetry={onRetry}>We can’t load this conversation. Please check your connection and try again.</Failed>}
        {!loading && !failed && messages.length === 0 && <Empty>No messages in this conversation yet.</Empty>}
        {!loading && !failed && messages.length > 0 && (
          <div className="grid content-start gap-3">
            {messages.map((message) => (
              <Message key={message.id} from={message.sender} who={message.who} time={messageTime(message.at)} needsReply={message.needs_reply} delivery={message.delivery}>
                {message.body}
              </Message>
            ))}
          </div>
        )}
      </div>
      <ReplyBox key={conversation.organizer_id} channelName={CHANNELS[channelOf(conversation)].label} onSend={onSend} />
    </section>
  );
}

export function ChatPage() {
  const [conversations, setConversations] = useState<Conversation[]>();
  const [selectedId, setSelectedId] = useState<string>();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [listLoaded, setListLoaded] = useState(false);
  const [listFailed, setListFailed] = useState(false);
  const [messagesLoaded, setMessagesLoaded] = useState(false);
  const [messagesFailed, setMessagesFailed] = useState(false);
  const [retryKey, setRetryKey] = useState(0);
  const [messagesRetryKey, setMessagesRetryKey] = useState(0);
  const [channel, setChannel] = useState<Channel | "all">("all");
  const [query, setQuery] = useState("");
  const selected = useMemo(() => conversations?.find((item) => item.organizer_id === selectedId), [conversations, selectedId]);
  const searched = useMemo(() => (conversations ?? []).filter((item) => matches(item, query)), [conversations, query]);
  const counts = useMemo(() => countByChannel(searched), [searched]);
  const shown = useMemo(() => searched.filter((item) => channel === "all" || channelOf(item) === channel), [searched, channel]);
  const retry = useCallback(() => setRetryKey((key) => key + 1), []);

  useEffect(() => {
    let active = true;
    const refresh = () => {
      loadConversations()
        .then((next) => {
          if (!active) return;
          setConversations(sortConversations(next));
          setListFailed(false);
          setListLoaded(true);
        })
        .catch(() => {
          if (!active) return;
          setListFailed(true);
          setListLoaded(true);
        });
    };
    refresh();
    const timer = window.setInterval(refresh, POLL_INTERVAL);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [retryKey]);

  useEffect(() => {
    if (!selectedId) return;
    let active = true;
    const refresh = () => {
      loadMessages(selectedId)
        .then((next) => {
          if (!active) return;
          setMessages(next);
          setMessagesFailed(false);
          setMessagesLoaded(true);
        })
        .catch(() => {
          if (!active) return;
          setMessagesFailed(true);
          setMessagesLoaded(true);
        });
    };
    refresh();
    const timer = window.setInterval(refresh, POLL_INTERVAL);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [messagesRetryKey, selectedId]);

  function selectConversation(id: string) {
    setSelectedId(id);
    setMessages([]);
    setMessagesLoaded(false);
    setMessagesFailed(false);
  }

  function backToList() {
    setSelectedId(undefined);
    setMessages([]);
    setMessagesLoaded(false);
    setMessagesFailed(false);
  }

  async function send(body: string) {
    if (!selectedId) return;
    const waiting = messages.findLast((message) => message.needs_reply);
    await sendReply(selectedId, body, waiting?.id);
    // show it now, not after the next check
    setMessagesRetryKey((key) => key + 1);
    retry();
  }

  const showList = !selectedId;
  return (
    <section className="grid gap-4">
      <PageTitle>Chat</PageTitle>
      {!listLoaded && <Loading />}
      {listLoaded && listFailed && <Failed onRetry={retry}>We can’t load the conversations. Please check your connection and try again.</Failed>}
      {listLoaded && !listFailed && conversations?.length === 0 && <Empty>No conversations yet. Organizer messages will appear here.</Empty>}
      {listLoaded && !listFailed && conversations && conversations.length > 0 && (
        <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(16rem,22rem)_minmax(0,1fr)]">
          <section className={cn("grid min-w-0 content-start gap-3", !showList && "hidden lg:grid")}>
            <h2 className="font-bold">Conversations</h2>
            <ChannelTabs counts={counts} value={channel} onChange={setChannel} />
            <label className="relative block">
              <span className="sr-only">Search chats</span>
              <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
              <Input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search chats" className="pl-9" />
            </label>
            <p className="text-xs text-muted-foreground">{shown.length} {shown.length === 1 ? "conversation" : "conversations"}</p>
            {shown.length === 0 ? (
              <Empty>No conversations match. Try another channel or search.</Empty>
            ) : (
              <ConversationList conversations={shown} selectedId={selectedId} onSelect={selectConversation} />
            )}
          </section>
          <div className={cn("min-w-0", showList && "hidden lg:block")}>
            <ConversationView conversation={selected} messages={messages} loading={!messagesLoaded} failed={messagesFailed} onRetry={() => setMessagesRetryKey((key) => key + 1)} onBack={backToList} onSend={send} />
          </div>
        </div>
      )}
    </section>
  );
}
