import React from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import rehypeHighlight from 'rehype-highlight';

import 'katex/dist/katex.min.css';
import 'highlight.js/styles/github-dark.css';
import { BookOpenCheck } from "lucide-react";

interface MarkdownRendererProps {
  content: string;
}

export function MarkdownRenderer({ content }: MarkdownRendererProps) {
  // Pre-process citations: [Kaynak: Doc.pdf, Bölüm: X] -> `[Kaynak: Doc.pdf, Bölüm: X]`
  // We use code block mapping so we can intercept it cleanly in ReactMarkdown
  const processedContent = content.replace(/\[(?:Kaynak|Source):(.*?)\]/g, '`[Kaynak: $1]`');

  return (
    <div className="prose prose-sm dark:prose-invert max-w-none break-words">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[rehypeKatex, rehypeHighlight]}
        components={{
          code: ({ node, className, children, ...props }) => {
            void node;
            const strChild = String(children);
            if (!className && strChild.startsWith('[Kaynak:')) {
              return (
                <span className="inline-flex cursor-default items-center gap-1 rounded-md border border-emerald-500/20 bg-emerald-500/10 px-1.5 py-0.5 text-xs font-semibold text-emerald-700 dark:text-emerald-300 transition-colors hover:bg-emerald-500/20">
                  <BookOpenCheck className="size-3" />
                  {strChild.replace('[Kaynak: ', '').replace(']', '')}
                </span>
              );
            }
            return (
              <code className={className} {...props}>
                {children}
              </code>
            );
          },
          table: ({ node, ...props }) => {
            void node;
            return (
              <div className="my-4 overflow-x-auto rounded-md border">
                <table className="min-w-full divide-y divide-border" {...props} />
              </div>
            );
          },
          th: ({ node, ...props }) => {
            void node;
            return <th className="bg-muted/50 px-4 py-2 text-left font-semibold" {...props} />;
          },
          td: ({ node, ...props }) => {
            void node;
            return <td className="border-t px-4 py-2" {...props} />;
          },
        }}
      >
        {processedContent}
      </ReactMarkdown>
    </div>
  );
}
