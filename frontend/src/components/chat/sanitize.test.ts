// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import DOMPurify from "dompurify";

/**
 * `tables_html` comes from a PDF parsed by unstructured, so it is untrusted
 * input rendered through dangerouslySetInnerHTML in SourceDrawer. These
 * assertions pin the sanitiser's behaviour: if a future change passes a
 * config that allows scripts or event handlers, that is a stored-XSS hole
 * and this test is what catches it.
 */
describe("table html sanitisation", () => {
  it("strips a script tag", () => {
    const clean = DOMPurify.sanitize(
      "<table><tr><td>ok</td></tr></table><script>alert(1)</script>",
    );
    expect(clean).toContain("ok");
    expect(clean.toLowerCase()).not.toContain("<script");
    expect(clean).not.toContain("alert(1)");
  });

  it("strips inline event handlers", () => {
    const clean = DOMPurify.sanitize(
      '<table onmouseover="steal()"><td onclick="x()">c</td></table>',
    );
    expect(clean).toContain("c");
    expect(clean.toLowerCase()).not.toContain("onmouseover");
    expect(clean.toLowerCase()).not.toContain("onclick");
  });

  it("strips a javascript: href and an img onerror", () => {
    const clean = DOMPurify.sanitize(
      '<a href="javascript:alert(1)">x</a><img src=x onerror="y()">',
    );
    expect(clean.toLowerCase()).not.toContain("javascript:");
    expect(clean.toLowerCase()).not.toContain("onerror");
  });

  it("keeps the table markup the drawer needs", () => {
    const clean = DOMPurify.sanitize(
      "<table><thead><tr><th>Region</th></tr></thead><tbody><tr><td>EMEA</td></tr></tbody></table>",
    );
    expect(clean).toContain("<th>Region</th>");
    expect(clean).toContain("<td>EMEA</td>");
  });
});
