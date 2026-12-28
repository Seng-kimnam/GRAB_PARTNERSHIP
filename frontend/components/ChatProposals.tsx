"use client";

import { useState } from "react";
import Link from "next/link";
import { ProposalPdfButton } from "@/components/ProposalPdfButton";
import { StatusBadge } from "@/components/StatusBadge";
import { Button } from "@/components/ui/button";
import { openFirst, type Status } from "@/lib/status";
import { cn } from "@/lib/utils";

export type ChatProposal = { id: string; code: string; name: string; status: Status };

const SHOWN = 3;

/** Which proposals this chat is about: open ones first, then the newest. The PDF opens without leaving the chat. */
export function ChatProposals({ proposals }: { proposals: ChatProposal[] }) {
  const [all, setAll] = useState(false);
  if (proposals.length === 0) return <p className="text-xs text-muted-foreground">No proposal sent yet</p>;
  const sorted = openFirst(proposals);
  const more = sorted.length - SHOWN;
  return (
    <div className="grid min-w-0 justify-items-start gap-2">
      <ul aria-label="Proposals in this chat" className={cn("grid max-h-[30dvh] w-full min-w-0 gap-2 overflow-y-auto", all ? "sm:max-h-[35dvh]" : "sm:max-h-none")}>
        {(all ? sorted : sorted.slice(0, SHOWN)).map((proposal) => (
          <li key={proposal.id} className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border p-2 pl-3">
            <Link href={`/requests/${proposal.id}`} className="min-w-0 truncate font-semibold text-info hover:underline focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">{proposal.name}</Link>
            <span className="text-xs text-muted-foreground">{proposal.code}</span>
            <StatusBadge status={proposal.status} />
            <span className="sm:ml-auto"><ProposalPdfButton requestId={proposal.id} title={proposal.name} /></span>
          </li>
        ))}
      </ul>
      {more > 0 && (
        <Button type="button" variant="ghost" size="sm" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? "Show less" : `Show ${more} more`}
        </Button>
      )}
    </div>
  );
}
