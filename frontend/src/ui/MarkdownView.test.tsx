import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { MarkdownView, renderMarkdown } from "./MarkdownView";

afterEach(cleanup);

describe("renderMarkdown", () => {
  it("renders the formatting an assistant message uses", () => {
    const html = renderMarkdown(
      "Fixed: **`>` was wrong**.\n\n- one\n- two\n\n```py\nprint(1)\n```",
    );
    expect(html).toContain("<strong>");
    expect(html).toContain("<li>one</li>");
    expect(html).toContain("<pre><code");
    expect(html).toContain("print(1)");
  });

  it.each([
    ["a script tag", "<script>window.pwned=1</script>hello"],
    ["an image handler", '<img src=x onerror="window.pwned=1">'],
    ["an inline handler", '<b onclick="x()">bold</b>'],
    ["an iframe", '<iframe src="https://evil.example"></iframe>'],
    ["a markdown image", "![x](https://evil.example/t.png)"],
    ["a style attribute", '<p style="position:fixed">x</p>'],
    ["an svg", "<svg onload=alert(1)><circle/></svg>"],
  ])("does not let %s through", (_name, source) => {
    const box = document.createElement("div");
    box.innerHTML = renderMarkdown(source);
    expect(
      box.querySelectorAll(
        "script,img,iframe,svg,object,embed,style,[onerror],[onclick],[onload],[style]",
      ),
    ).toHaveLength(0);
  });

  it("drops the target of links that are not https or in-app", () => {
    for (const bad of [
      "[x](javascript:alert(1))",
      "[x](data:text/html,<b>)",
      "[x](http://plain.example)",
      "[x](//protocol-relative.example)",
      "[x](vbscript:run)",
    ]) {
      const html = renderMarkdown(bad);
      expect(html, bad).not.toMatch(/href=/i);
    }
  });

  it("keeps https and in-app links and makes them safe to follow", () => {
    const html = renderMarkdown(
      "[docs](https://example.com/a) and [file](#source-title)",
    );
    expect(html).toContain('href="https://example.com/a"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain('target="_blank"');
    expect(html).toContain('href="#source-title"');
    expect(html).not.toMatch(/href="#source-title"[^>]*target/);
  });

  it("links bare https addresses and renders headings as bold lines", () => {
    const html = renderMarkdown("# Title\n\nsee https://example.com/x");
    expect(html).toContain("<p><strong>Title</strong></p>");
    expect(html).toContain('href="https://example.com/x"');
    expect(html).not.toContain("<h1");
  });

  it("shows code as text, never as markup", () => {
    const html = renderMarkdown("```\n<script>alert(1)</script>\n```");
    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script");
  });
});

describe("MarkdownView", () => {
  it("renders into the page without executing anything", () => {
    (window as unknown as { pwned?: number }).pwned = 0;
    render(
      <MarkdownView text={'<img src=x onerror="window.pwned=1"> **safe**'} />,
    );
    expect(screen.getByText("safe")).toBeInTheDocument();
    expect((window as unknown as { pwned: number }).pwned).toBe(0);
  });
});
