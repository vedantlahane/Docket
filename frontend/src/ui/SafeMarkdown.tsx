import Markdown from "react-markdown";
import rehypeSanitize from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import { cn } from "@/lib/cn";

export interface SafeMarkdownProps {
  content: string;
  className?: string;
}

export function SafeMarkdown({ content, className }: SafeMarkdownProps) {
  return (
    <div
      className={cn(
        "space-y-2 text-body text-ink [&_code]:font-mono [&_code]:text-meta [&_pre]:overflow-x-auto [&_pre]:border [&_pre]:border-line [&_pre]:bg-paper-2 [&_pre]:p-3 [&_pre]:font-mono [&_pre]:text-meta [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5",
        className,
      )}
    >
      <Markdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeSanitize]}>
        {content}
      </Markdown>
    </div>
  );
}
