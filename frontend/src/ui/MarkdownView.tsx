import DOMPurify from "dompurify";
import MarkdownIt from "markdown-it";
import { useMemo } from "react";
import styles from "./MarkdownView.module.css";

/**
 * The only place agent-written markdown becomes markup. Raw HTML in the source is not parsed
 * (`html: false`), images and tables are not rendered, and the result is sanitised with a strict
 * allowlist before it reaches the page. Links are limited to `https:` and in-app routes.
 */
const md = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: false,
  typographer: false,
}).disable(["image", "table"]);

// Headings in a chat message must not compete with the panel's own: render them as bold lines.
md.renderer.rules.heading_open = () => "<p><strong>";
md.renderer.rules.heading_close = () => "</strong></p>\n";

const ALLOWED_TAGS = [
  "p",
  "br",
  "strong",
  "em",
  "del",
  "code",
  "pre",
  "ul",
  "ol",
  "li",
  "blockquote",
  "hr",
  "a",
];
const ALLOWED_ATTR = ["href", "title", "rel", "target"];
const SAFE_URI = /^(?:https:\/\/|#|\/(?!\/))/i;

let hooked = false;
function ensureHook() {
  if (hooked) return;
  hooked = true;
  DOMPurify.addHook("afterSanitizeAttributes", (node) => {
    if (!(node instanceof Element) || node.tagName !== "A") return;
    const href = node.getAttribute("href");
    if (href && !SAFE_URI.test(href)) node.removeAttribute("href");
    node.setAttribute("rel", "noopener noreferrer");
    if (node.getAttribute("href")?.startsWith("https://"))
      node.setAttribute("target", "_blank");
    else node.removeAttribute("target");
  });
}

export function renderMarkdown(source: string): string {
  ensureHook();
  return DOMPurify.sanitize(md.render(source), {
    ALLOWED_TAGS,
    ALLOWED_ATTR,
    ALLOWED_URI_REGEXP: SAFE_URI,
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
  });
}

export function MarkdownView({ text }: { text: string }) {
  const html = useMemo(() => renderMarkdown(text), [text]);
  return (
    <div
      className={styles.markdown}
      // Sanitised above; this is the only dangerouslySetInnerHTML for agent output.
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
