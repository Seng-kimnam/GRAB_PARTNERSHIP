"use client";

import { Send } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";

const MAX_LENGTH = 4000; // the same limit as the backend

/** Staff write to the organizer. The text stays in the box when it can't be saved. */
export function ReplyBox({ channelName, onSend }: { channelName: string; onSend: (body: string) => Promise<void> }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const body = text.trim();

  async function send() {
    if (!body || busy) return;
    setBusy(true);
    setFailed(false);
    try {
      await onSend(body);
      setText("");
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="grid gap-2 border-t p-4"
      onSubmit={(event) => {
        event.preventDefault();
        void send();
      }}
    >
      <label htmlFor="chat-reply" className="text-xs text-muted-foreground">Reply on {channelName}</label>
      <div className="flex min-w-0 items-end gap-2">
        <Textarea
          id="chat-reply"
          className="max-h-40 min-w-0 flex-1"
          value={text}
          maxLength={MAX_LENGTH}
          placeholder="Write a message"
          aria-invalid={failed}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            // Enter sends, Shift + Enter makes a new line. Not while a Khmer or Chinese keyboard is choosing a word
            if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
            event.preventDefault();
            void send();
          }}
        />
        <Button type="submit" disabled={!body || busy}>
          <Send aria-hidden="true" />
          {busy ? "Sending…" : "Send"}
        </Button>
      </div>
      {failed && <p role="alert" className="text-sm font-semibold text-danger">We couldn’t send this. Please check your connection and try again.</p>}
    </form>
  );
}
