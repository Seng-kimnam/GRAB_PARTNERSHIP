"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { proposalPdf } from "@/lib/api";
import { notify } from "@/lib/notifications";

/** Opens the PDF in a new tab, so staff keep the page they are on. */
export function ProposalPdfButton({ requestId }: { requestId: string }) {
  const [opening, setOpening] = useState(false);

  async function open() {
    // the tab opens during the click. After the wait, the browser would block it
    const tab = window.open("", "_blank");
    if (tab) tab.opener = null;
    setOpening(true);
    try {
      const url = await proposalPdf(requestId);
      if (tab) tab.location.href = url;
      else window.location.assign(url);
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch {
      tab?.close();
      notify.error("We couldn’t open the PDF. Please try again.");
    } finally {
      setOpening(false);
    }
  }

  return <Button type="button" variant="outline" disabled={opening} onClick={() => void open()}>{opening ? "Opening…" : "Open proposal PDF"}</Button>;
}
