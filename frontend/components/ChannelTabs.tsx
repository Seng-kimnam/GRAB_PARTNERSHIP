import { siGmail, siMessenger, siTelegram, type SimpleIcon } from "simple-icons";
import { cn } from "@/lib/utils";

/** Where the organizer writes to us (D-66). The reply goes back the same way. */
export const CHANNELS = {
  telegram: { label: "Telegram", logo: siTelegram, color: "text-telegram" },
  messenger: { label: "Messenger", logo: siMessenger, color: "text-messenger" },
  email: { label: "Email", logo: siGmail, color: "text-gmail" }, // our mailbox is a Gmail address
} satisfies Record<string, { label: string; logo: SimpleIcon; color: string }>;

export type Channel = keyof typeof CHANNELS;

/** The real logo, always 20px, with a little space around it so the round edges are not cut. The channel name is always next to it, so a screen reader skips the logo. */
function ChannelLogo({ channel }: { channel: Channel }) {
  const { logo, color } = CHANNELS[channel];
  return (
    <svg viewBox="-1 -1 26 26" fill="currentColor" className={cn("size-5 shrink-0 overflow-visible", color)} aria-hidden="true">
      <path d={logo.path} />
    </svg>
  );
}

/** A small label with the channel logo and name. */
export function ChannelBadge({ channel, className }: { channel: Channel; className?: string }) {
  return (
    <span className={cn("inline-flex shrink-0 items-center gap-1.5 text-xs text-muted-foreground", className)}>
      <ChannelLogo channel={channel} />
      {CHANNELS[channel].label}
    </span>
  );
}

/** One chip for each channel, with the number. On a phone the row scrolls sideways, like StatusTabs. */
export function ChannelTabs({
  counts,
  value,
  onChange,
}: {
  counts: Record<Channel, number>;
  value: Channel | "all";
  onChange: (c: Channel | "all") => void;
}) {
  const all = Object.values(counts).reduce((a, b) => a + b, 0);
  const tabs: (Channel | "all")[] = ["all", ...(Object.keys(CHANNELS) as Channel[])];
  return (
    <div
      role="group"
      aria-label="Channel"
      className="-mx-4 flex gap-1.5 overflow-x-auto px-4 py-1 sm:mx-0 sm:flex-wrap sm:px-0"
    >
      {tabs.map((id) => (
        <button
          key={id}
          type="button"
          aria-pressed={value === id}
          onClick={() => onChange(id)}
          className={cn(
            "inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-full border bg-card px-3.5 text-xs font-semibold whitespace-nowrap hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none sm:min-h-9",
            value === id && "border-foreground bg-foreground text-background hover:bg-foreground",
          )}
        >
          {id !== "all" && <ChannelLogo channel={id} />}
          {id === "all" ? `All ${all}` : `${CHANNELS[id].label} ${counts[id]}`}
        </button>
      ))}
    </div>
  );
}
