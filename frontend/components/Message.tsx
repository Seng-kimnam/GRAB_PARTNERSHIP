import { Bot } from "lucide-react";
import { cn } from "@/lib/utils";

/**
 * One chat bubble. The organizer is on the left in grey. The bot is on the right in light green with a small icon, staff on
 * the right in solid green. The name is above the bubble and the time is under it. A marigold line marks one that needs a reply.
 */
export function Message({
  from,
  who,
  time,
  needsReply,
  delivery,
  children,
}: {
  from: "staff" | "organizer" | "bot";
  who: string | null;
  time: string;
  needsReply?: boolean;
  delivery?: string;
  children: React.ReactNode;
}) {
  const name = from === "bot" ? "Bot" : from === "staff" ? (who && who !== "Staff" ? `Staff · ${who}` : "Staff") : who || "Organizer";
  return (
    <div className={cn("grid w-fit max-w-[85%] gap-1 sm:max-w-[70%]", from !== "organizer" && "ml-auto justify-items-end")}>
      <p className="flex items-center gap-1 px-1 text-xs font-bold">
        {from === "bot" && <Bot className="size-4" aria-hidden="true" />}
        {name}
      </p>
      <p
        className={cn(
          "w-fit rounded-xl px-3.5 py-2 wrap-anywhere whitespace-pre-line",
          from === "organizer" && "rounded-bl-sm bg-muted",
          from === "bot" && "rounded-br-sm bg-selected text-selected-foreground",
          from === "staff" && "rounded-br-sm bg-staff text-staff-foreground",
          needsReply && "ring-2 ring-highlight",
        )}
      >
        {children}
      </p>
      <p className="px-1 text-xs text-muted-foreground">
        {time}
        {needsReply && ". Needs a reply"}
        {from !== "organizer" && delivery === "waiting" && ". Sending…"}
        {from !== "organizer" && delivery === "failed" && <span className="font-bold text-danger">. Not sent</span>}
      </p>
    </div>
  );
}
