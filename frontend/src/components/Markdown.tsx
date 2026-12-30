import React from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize';
import Mermaid from './Mermaid';

const schema = {
  ...defaultSchema,
  attributes: {
    ...(defaultSchema.attributes || {}),
    code: [...((defaultSchema.attributes || {}).code || []), ['className', /^language-./]],
    th: [...((defaultSchema.attributes || {}).th || []), 'align'],
    td: [...((defaultSchema.attributes || {}).td || []), 'align'],
  },
};

export default function Markdown({ children }: { children: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[[rehypeSanitize, schema]]}
        components={{
          pre({ children }) {
            const child: any = Array.isArray(children) ? children[0] : children;
            const cls: string = child?.props?.className || '';
            if (typeof cls === 'string' && cls.includes('language-mermaid')) {
              const chart = String(child?.props?.children ?? '').replace(/\n$/, '');
              return <Mermaid chart={chart} />;
            }
            return <pre>{children}</pre>;
          },
          a({ children, href, ...props }) {
            const safeHref = href && /^https?:\/\//i.test(href) ? href : undefined;
            return (
              <a href={safeHref} target="_blank" rel="noopener noreferrer nofollow" {...props}>
                {children}
              </a>
            );
          },
        }}
      >
        {children || ''}
      </ReactMarkdown>
    </div>
  );
}
