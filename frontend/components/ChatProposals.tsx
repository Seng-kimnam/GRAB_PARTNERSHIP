import Link from "next/link";
import { ProposalPdfButton } from "@/components/ProposalPdfButton";
import { StatusBadge } from "@/components/StatusBadge";
import type { Status } from "@/lib/status";

export type ChatProposal = { id: string; code: string; name: string; status: Status };

/** Which proposals this chat is about, the newest first. The PDF opens without leaving the chat. */
export function ChatProposals({ proposals }: { proposals: ChatProposal[] }) {
  if (proposals.length === 0) return <p className="text-xs text-muted-foreground">No proposal sent yet</p>;
  return (
    <ul aria-label="Proposals in this chat" className="grid max-h-36 min-w-0 gap-2 overflow-y-auto">
      {proposals.map((proposal) => (
        <li key={proposal.id} className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border p-2 pl-3">
          <Link href={`/requests/${proposal.id}`} className="min-w-0 truncate font-semibold text-info hover:underline focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">{proposal.name}</Link>
          <span className="text-xs text-muted-foreground">{proposal.code}</span>
          <StatusBadge status={proposal.status} />
          <span className="sm:ml-auto"><ProposalPdfButton requestId={proposal.id} title={proposal.name} /></span>
        </li>
      ))}
    </ul>
  );
}
