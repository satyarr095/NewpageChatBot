// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { ProjectCard } from "./ProjectCard";
import type { ProjectResponse } from "../../types/api";

const project: ProjectResponse = {
  id: "p1",
  name: "Quarterly review",
  description: null,
  created_at: "2026-12-09T10:00:00Z",
};

function render(deleting = false): string {
  return renderToStaticMarkup(
    <MemoryRouter>
      <ProjectCard project={project} onDelete={vi.fn()} deleting={deleting} />
    </MemoryRouter>,
  );
}

describe("project card delete", () => {
  it("offers a delete control named after the project", () => {
    expect(render()).toContain('aria-label="Delete project: Quarterly review"');
  });

  it("keeps the delete button outside the card's link", () => {
    // An interactive element nested in an anchor is invalid HTML, and
    // browsers disagree about which one receives the click -- unacceptable
    // for a control that destroys data.
    const html = render();
    const anchor = html.slice(html.indexOf("<a"), html.indexOf("</a>"));
    expect(anchor).not.toContain("<button");
  });

  it("shows the control at rest, not only on hover", () => {
    // It was hover-only on the chat list, which read as "no delete exists"
    // and was unreachable on a touch screen.
    const html = render();
    const button = html.slice(html.indexOf("<button"));
    expect(button).not.toContain("opacity-0");
    expect(button).toContain("opacity-70");
  });

  it("disables the control while a delete is in flight", () => {
    expect(render(true)).toContain("disabled");
  });
});
