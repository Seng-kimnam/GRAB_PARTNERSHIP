"use client";

import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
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
import { openProposalPdfTab, proposalPdfTitle, startProposalPdfLoad } from "@/lib/proposal-pdf";

type LoadedPdf = {
  key: string;
  url: string | null;
  failed: boolean;
};

const SLOW_MS = 5000;

/** Opens the proposal PDF in a dialog, so staff keep the page they are on. */
export function ProposalPdfButton({ requestId, title }: { requestId: string; title?: string }) {
  const [open, setOpen] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<LoadedPdf | null>(null);
  const [shownUrl, setShownUrl] = useState<string | null>(null);
  const content = useRef<HTMLDivElement>(null);
  const [slowUrl, setSlowUrl] = useState<string | null>(null);

  const loadKey = open ? `${requestId}:${attempt}` : null;
  const current = loadKey && loaded?.key === loadKey ? loaded : null;
  const pdfUrl = current?.url ?? null;
  // Many phones can't show a PDF inside a page. They would show an empty box
  const canShow = !open || navigator.pdfViewerEnabled !== false;
  const loading = Boolean(loadKey && (!current || (pdfUrl && canShow && shownUrl !== pdfUrl && slowUrl !== pdfUrl)));
  const slow = Boolean(pdfUrl && canShow && slowUrl === pdfUrl && shownUrl !== pdfUrl);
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

  // Some browsers never say that the PDF is shown. Then we stop waiting, and give the link too
  useEffect(() => {
    if (!pdfUrl) return;
    const timer = setTimeout(() => setSlowUrl(pdfUrl), SLOW_MS);
    return () => clearTimeout(timer);
  }, [pdfUrl]);

  // The browser's PDF viewer takes the keyboard when it starts, and then Esc does not close the dialog.
  // Take it back for a moment only, so staff can still click or tab into the PDF later
  useEffect(() => {
    if (!shownUrl || shownUrl !== pdfUrl) return;
    const takeBack = () => {
      if (document.activeElement instanceof HTMLIFrameElement) content.current?.focus();
    };
    takeBack();
    const timer = setInterval(takeBack, 100);
    const stop = setTimeout(() => clearInterval(timer), 1500);
    return () => {
      clearInterval(timer);
      clearTimeout(stop);
    };
  }, [shownUrl, pdfUrl]);

  function handleOpenChange(nextOpen: boolean) {
    setOpen(nextOpen);
    if (nextOpen) setAttempt((count) => count + 1);
  }

  async function openTab() {
    if (!(await openProposalPdfTab(requestId, proposalPdf))) toast.error("We couldn’t open the PDF in a new tab. Please try again.");
  }

  const newTab = (label: string) => (
    <button type="button" onClick={openTab} className="font-semibold text-info underline focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">{label}</button>
  );

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogTrigger asChild>
        <Button type="button" variant="outline">Open proposal PDF</Button>
      </DialogTrigger>
      <DialogContent ref={content} className="flex h-[85dvh] w-[calc(100%-1rem)] max-w-none flex-col gap-3 p-4 sm:w-[calc(100%-2rem)] sm:max-w-5xl sm:gap-4 sm:p-6">
        <DialogHeader className="min-w-0 pr-8 text-left">
          <DialogTitle className="truncate text-sm leading-normal font-bold">{heading}</DialogTitle>
          <DialogDescription className="sr-only">
            Preview of the proposal PDF file.
          </DialogDescription>
        </DialogHeader>
        <div className="relative flex min-h-0 flex-1 flex-col gap-3">
          {loading && <div className="absolute inset-0 bg-background"><Loading /></div>}
          {failed && (
            <Failed onRetry={() => setAttempt((count) => count + 1)}>
              Couldn’t load, {newTab("open in new tab")}.
            </Failed>
          )}
          {pdfUrl && !canShow && <p className="rounded-lg border p-4">This device can’t show the PDF here, {newTab("open in new tab")}.</p>}
          {slow && <p className="text-xs text-muted-foreground">Couldn’t load, {newTab("open in new tab")}.</p>}
          {pdfUrl && canShow && (
            <iframe
              src={pdfUrl}
              title={heading}
              onLoad={() => setShownUrl(pdfUrl)}
              className="min-h-0 w-full flex-1 rounded-md border bg-muted"
            />
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
