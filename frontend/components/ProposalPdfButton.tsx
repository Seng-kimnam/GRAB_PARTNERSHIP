"use client";

import { useEffect, useState } from "react";
import { Failed, Loading } from "@/components/PageState";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { proposalPdf } from "@/lib/api";
import { proposalPdfTitle, startProposalPdfLoad } from "@/lib/proposal-pdf";

type LoadedPdf = {
  key: string;
  url: string | null;
  failed: boolean;
};

/** Opens the proposal PDF in a dialog, so staff keep the page they are on. */
export function ProposalPdfButton({ requestId, title }: { requestId: string; title?: string }) {
  const [open, setOpen] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<LoadedPdf | null>(null);

  const loadKey = open ? `${requestId}:${attempt}` : null;
  const current = loadKey && loaded?.key === loadKey ? loaded : null;
  const loading = Boolean(loadKey && !current);
  const pdfUrl = current?.url ?? null;
  const failed = Boolean(current?.failed);
  const heading = proposalPdfTitle(title);

  useEffect(() => {
    if (!open || !loadKey) return;
    return startProposalPdfLoad(requestId, {
      load: proposalPdf,
      onReady: (url) => setLoaded({ key: loadKey, url, failed: false }),
      onError: () => setLoaded({ key: loadKey, url: null, failed: true }),
    });
  }, [open, requestId, loadKey]);

  function handleOpenChange(nextOpen: boolean) {
    setOpen(nextOpen);
    if (nextOpen) setAttempt((count) => count + 1);
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogTrigger asChild>
        <Button type="button" variant="outline">Open proposal PDF</Button>
      </DialogTrigger>
      <DialogContent className="flex h-[85dvh] w-[calc(100%-1rem)] max-w-none flex-col gap-3 p-4 sm:w-[calc(100%-2rem)] sm:max-w-5xl sm:gap-4 sm:p-6">
        <DialogHeader className="min-w-0 pr-8 text-left">
          <DialogTitle className="truncate text-sm leading-normal font-bold">{heading}</DialogTitle>
          <DialogDescription className="sr-only">
            Preview of the proposal PDF file.
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1">
          {loading && <Loading />}
          {failed && (
            <Failed onRetry={() => setAttempt((count) => count + 1)}>
              We couldn’t open the PDF. Please try again.
            </Failed>
          )}
          {pdfUrl && (
            <iframe
              src={pdfUrl}
              title={heading}
              className="h-full w-full rounded-md border bg-muted"
            />
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
