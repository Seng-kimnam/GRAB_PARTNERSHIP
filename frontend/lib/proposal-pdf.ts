/** Dialog heading for a proposal PDF. */
export function proposalPdfTitle(title?: string): string {
  const clean = title?.trim();
  return clean ? `${clean} — Proposal PDF` : "Proposal PDF";
}

/**
 * Loads a private proposal PDF blob URL for the dialog and guarantees
 * the object URL is revoked when the dialog closes, retries, or unmounts.
 */
export function startProposalPdfLoad(
  requestId: string,
  {
    load,
    revoke = (url: string) => URL.revokeObjectURL(url),
    onReady,
    onError,
  }: {
    load: (id: string) => Promise<string>;
    revoke?: (url: string) => void;
    onReady: (url: string) => void;
    onError: () => void;
  },
): () => void {
  let active = true;
  let createdUrl: string | null = null;

  void load(requestId)
    .then((url) => {
      if (!active) {
        revoke(url);
        return;
      }
      createdUrl = url;
      onReady(url);
    })
    .catch(() => {
      if (!active) return;
      onError();
    });

  return () => {
    active = false;
    if (createdUrl) {
      const urlToRevoke = createdUrl;
      createdUrl = null;
      revoke(urlToRevoke);
    }
  };
}
