"use client";

import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

/** Render model prose as React elements, with raw HTML and remote images disabled. */
export default function FormattedText({children,inline=false}:{children:string;inline?:boolean}) {
 const content=<ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml
  allowedElements={inline?['strong','em','code','a','del','br']:undefined}
  disallowedElements={inline?undefined:['img']} unwrapDisallowed={inline}
  components={{a:({children,href})=><a href={href} target="_blank" rel="noopener noreferrer">{children}</a>}}
 >{children}</ReactMarkdown>;
 return inline?<span className="formatted-inline">{content}</span>:<div className="formatted-text">{content}</div>;
}
