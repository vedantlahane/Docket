import pdfWorkerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";

pdfjs.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

export interface PdfPageViewerProps {
  url: string;
  pageNumber?: number;
  onPageCountChange?: (numPages: number) => void;
  overlay?: ReactNode;
}

export default function PdfPageViewer({
  url,
  pageNumber = 1,
  onPageCountChange,
  overlay,
}: PdfPageViewerProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = useState(440);
  const [numPages, setNumPages] = useState<number>(1);
  const [loadFailed, setLoadFailed] = useState(false);

  useEffect(() => {
    setLoadFailed(false);
  }, [url]);

  useEffect(() => {
    const node = containerRef.current;
    if (!node) return;
    const measure = () => {
      const next = Math.floor(node.getBoundingClientRect().width);
      if (next > 120) {
        setContainerWidth(next);
      }
    };
    measure();
    if (typeof ResizeObserver === "undefined") {
      return;
    }
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  if (loadFailed) {
    return (
      <div className="flex aspect-4/5 w-full items-center justify-center p-4 text-center text-body text-ink-2">
        Could not render PDF preview. Use Download original to view locally.
      </div>
    );
  }

  return (
    <div ref={containerRef} className="w-full">
      <Document
        file={url}
        loading={
          <div className="flex aspect-4/5 w-full items-center justify-center text-body text-ink-2">
            Loading PDF...
          </div>
        }
        onLoadSuccess={({ numPages: count }) => {
          setNumPages(count);
          onPageCountChange?.(count);
        }}
        onLoadError={() => setLoadFailed(true)}
      >
        <div className="relative inline-block w-full">
          <Page
            pageNumber={Math.max(1, Math.min(pageNumber, numPages))}
            renderTextLayer={false}
            renderAnnotationLayer={false}
            width={containerWidth}
          />
          {overlay}
        </div>
      </Document>
    </div>
  );
}
