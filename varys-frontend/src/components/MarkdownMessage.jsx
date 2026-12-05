import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

// Renders an assistant reply as Markdown (the model answers with **bold**, bullet lists and
// sometimes tables). Tailwind's preflight strips default list/heading/table styles, so each
// element gets its spacing back here. Raw HTML in the reply is not rendered.

// react-markdown passes its syntax-tree `node` as a prop; drop it so it isn't spread onto the DOM.
function styled(Tag, className, extraProps = {}) {
  return function StyledElement(props) {
    const { node: _node, ...rest } = props;
    return <Tag className={className} {...extraProps} {...rest} />;
  };
}

function Table(props) {
  const { node: _node, ...rest } = props;
  return (
    <div className="my-2 overflow-x-auto">
      <table className="w-full border-collapse text-left text-xs" {...rest} />
    </div>
  );
}

const components = {
  p: styled("p", "my-2 first:mt-0 last:mb-0"),
  ul: styled("ul", "my-2 list-disc space-y-1 pl-5"),
  ol: styled("ol", "my-2 list-decimal space-y-1 pl-5"),
  li: styled("li", "pl-1 [&>ul]:my-1 [&>ol]:my-1"),
  // Chat bubbles are small; cap heading sizes so a "# Title" doesn't dominate the reply.
  h1: styled("h3", "mt-3 mb-2 text-base font-semibold first:mt-0"),
  h2: styled("h3", "mt-3 mb-2 text-base font-semibold first:mt-0"),
  h3: styled("h4", "mt-3 mb-1 font-semibold first:mt-0"),
  h4: styled("h4", "mt-3 mb-1 font-semibold first:mt-0"),
  strong: styled("strong", "font-semibold"),
  a: styled("a", "text-blue-600 underline underline-offset-2", { target: "_blank", rel: "noreferrer" }),
  blockquote: styled("blockquote", "my-2 border-l-2 border-muted-foreground/30 pl-3 italic text-muted-foreground"),
  hr: styled("hr", "my-3 border-border"),
  code: styled("code", "rounded bg-background px-1 py-0.5 font-mono text-xs"),
  pre: styled("pre", "my-2 overflow-x-auto rounded bg-background p-3 text-xs"),
  table: Table,
  th: styled("th", "border border-border bg-background px-2 py-1 font-semibold"),
  td: styled("td", "border border-border px-2 py-1 align-top"),
};

export default function MarkdownMessage({ content }) {
  return (
    <div className="break-words">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {content}
      </ReactMarkdown>
    </div>
  );
}
