import { useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

export interface PdfPageViewerProps {
  url: string;
  pageNumber?: number;
}

export default function PdfPageViewer({ url, pageNumber = 1 }: PdfPageViewerProps) {
  const [numPages, setNumPages] = useState<number>(1);
  const [loadFailed, setLoadFailed] = useState(false);

  if (loadFailed) {
    return (
      <div className="flex aspect-4/5 w-full items-center justify-center p-4 text-center text-body text-ink-2">
        Could not render PDF preview. Use Download original to view locally.
      </div>
    );
  }

  return (
    <div className="w-full">
      <Document
        file={url}
        loading={
          <div className="flex aspect-4/5 w-full items-center justify-center text-body text-ink-2">
            Loading PDF...
          </div>
        }
        onLoadSuccess={({ numPages: count }) => setNumPages(count)}
        onLoadError={() => setLoadFailed(true)}
      >
        <Page
          pageNumber={Math.min(pageNumber, numPages)}
          renderTextLayer={false}
          renderAnnotationLayer={false}
          width={380}
        />
      </Document>
    </div>
  );
}
