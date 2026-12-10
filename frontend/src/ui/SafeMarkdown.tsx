import type { Components } from "react-markdown";
import Markdown from "react-markdown";
import rehypeSanitize from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import { cn } from "@/lib/cn";

export interface SafeMarkdownProps {
  content: string;
  className?: string;
}

const MARKDOWN_COMPONENTS: Components = {
  p: ({ children }) => <p className="text-body text-ink">{children}</p>,
  pre: ({ children }) => (
    <pre className="overflow-x-auto border border-line bg-paper-2 p-3 font-mono text-meta text-ink">
      {children}
    </pre>
  ),
  code: ({ children }) => <code className="font-mono text-meta text-ink">{children}</code>,
  ul: ({ children }) => <ul className="list-disc space-y-1 pl-5 text-body text-ink">{children}</ul>,
  ol: ({ children }) => (
    <ol className="list-decimal space-y-1 pl-5 text-body text-ink">{children}</ol>
  ),
  strong: ({ children }) => <strong className="font-semibold text-ink">{children}</strong>,
  a: ({ href, children }) => (
    <a
      href={href}
      rel="noopener noreferrer"
      target="_blank"
      className="text-ink underline underline-offset-4 hover:text-ink-2"
    >
      {children}
    </a>
  ),
};

export function SafeMarkdown({ content, className }: SafeMarkdownProps) {
  return (
    <div className={cn("space-y-2 text-body text-ink", className)}>
      <Markdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[rehypeSanitize]}
        components={MARKDOWN_COMPONENTS}
      >
        {content}
      </Markdown>
    </div>
  );
}
