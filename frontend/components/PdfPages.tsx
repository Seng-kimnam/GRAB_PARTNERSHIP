"use client";

import { useEffect, useRef, useState } from "react";
import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";

/** Draws the PDF pages here, so it looks the same in every browser. Safari and phones often can't show a PDF inside a page. */
export function PdfPages({ url, title, onReady, onError }: {
  url: string;
  title: string;
  onReady: () => void;
  onError: () => void;
}) {
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const callbacks = useRef({ onReady, onError });
  useEffect(() => {
    callbacks.current = { onReady, onError };
  });

  useEffect(() => {
    let active = true;
    let stop: (() => void) | undefined;
    (async () => {
      const pdfjs = await import("pdfjs-dist/legacy/build/pdf.mjs");
      if (!active) return;
      pdfjs.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/legacy/build/pdf.worker.min.mjs", import.meta.url).toString();
      const task = pdfjs.getDocument({ url });
      stop = () => void task.destroy();
      const loaded = await task.promise;
      if (active) setPdf(loaded);
    })().catch(() => {
      if (active) callbacks.current.onError();
    });
    return () => {
      active = false;
      stop?.();
    };
  }, [url]);

  return (
    <div role="region" aria-label={title} tabIndex={0} className="min-h-0 w-full flex-1 overflow-y-auto rounded-md border bg-muted p-2 focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 sm:p-4">
      <div className="mx-auto grid max-w-4xl gap-3">
        {pdf && Array.from({ length: pdf.numPages }, (_, i) => (
          <PdfPage
            key={i}
            pdf={pdf}
            number={i + 1}
            onDrawn={i === 0 ? () => callbacks.current.onReady() : undefined}
            onError={i === 0 ? () => callbacks.current.onError() : undefined}
          />
        ))}
      </div>
    </div>
  );
}

/** One page. It is drawn only when staff scroll near it, so a long PDF stays fast. */
function PdfPage({ pdf, number, onDrawn, onError }: {
  pdf: PDFDocumentProxy;
  number: number;
  onDrawn?: () => void;
  onError?: () => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const callbacks = useRef({ onDrawn, onError });

  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    let active = true;
    let task: RenderTask | undefined;

    async function draw(target: HTMLCanvasElement) {
      const page = await pdf.getPage(number);
      if (!active) return;
      const natural = page.getViewport({ scale: 1 });
      // sharp on a phone too, but not so big that Safari refuses the canvas
      const width = Math.min(target.clientWidth * Math.min(window.devicePixelRatio || 1, 2) * 1.25, 2400);
      const viewport = page.getViewport({ scale: width / natural.width });
      target.width = Math.floor(viewport.width);
      target.height = Math.floor(viewport.height);
      target.style.aspectRatio = `${natural.width} / ${natural.height}`;
      task = page.render({ canvas: target, viewport });
      await task.promise;
      if (active) callbacks.current.onDrawn?.();
    }

    const observer = new IntersectionObserver((entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      observer.disconnect();
      draw(element).catch(() => {
        if (active) callbacks.current.onError?.();
      });
    }, { rootMargin: "600px" });
    observer.observe(element);
    return () => {
      active = false;
      observer.disconnect();
      task?.cancel();
    };
  }, [pdf, number]);

  return <canvas ref={canvas} role="img" aria-label={`Page ${number} of ${pdf.numPages}`} className="aspect-[210/297] w-full rounded-sm bg-card shadow-sm" />;
}
