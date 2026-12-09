// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { AssistantMessage } from "./AssistantMessage";

/**
 * Citation rendering, tested through the real component rather than the
 * regex, because the thing that can break is the interaction between
 * markdown parsing and the `[n]` substitution -- not the pattern itself.
 */

function render(content: string): string {
  return renderToStaticMarkup(
    <AssistantMessage content={content} sources={[]} status="complete" onOpenSource={vi.fn()} />,
  );
}

describe("citation markers", () => {
  it("turns [1][3] into two separate chips", () => {
    const html = render("EMEA led revenue [1][3].");
    expect(html).toContain('aria-label="Open source 1"');
    expect(html).toContain('aria-label="Open source 3"');
    // The literal brackets are consumed, not left beside the chip.
    expect(html).not.toContain("[1]");
  });

  it("leaves a non-numeric bracket as plain text", () => {
    const html = render("See appendix [x] for detail.");
    expect(html).toContain("[x]");
    expect(html).not.toContain("Open source");
  });

  it("leaves a marker inside a code span as literal text", () => {
    const html = render("Use `items[1]` to index.");
    expect(html).toContain("items[1]");
    expect(html).not.toContain("Open source 1");
  });

  it("leaves a marker inside a fenced code block as literal text", () => {
    // A fenced block is where a model is most likely to emit [0] or [1] as
    // real code; turning that into a citation chip would corrupt the snippet.
    const html = render("```python\nrows = data[1]\n```");
    expect(html).toContain("data[1]");
    expect(html).not.toContain("Open source 1");
  });

  it("renders a chip inside a list item and a bold span", () => {
    const list = render("- First point [2]");
    expect(list).toContain('aria-label="Open source 2"');
    const bold = render("**Revenue rose [4]**");
    expect(bold).toContain('aria-label="Open source 4"');
  });

  it("renders a gfm table", () => {
    const html = render("| a | b |\n| - | - |\n| 1 | 2 |");
    expect(html).toContain("<table");
    expect(html).toContain("<th");
  });

  it("marks a partial answer as stopped", () => {
    const html = renderToStaticMarkup(
      <AssistantMessage content="Half an" sources={[]} status="partial" onOpenSource={vi.fn()} />,
    );
    expect(html).toContain("Stopped");
  });
});
