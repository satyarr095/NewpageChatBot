import { Link } from "react-router-dom";
import type { ProjectResponse } from "../../types/api";

function formatDate(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(parsed);
}

/**
 * The whole card is one link rather than a clickable div: keyboard users get
 * it for free, and middle-click and "open in new tab" behave as expected.
 */
export function ProjectCard({ project }: { project: ProjectResponse }) {
  return (
    <Link
      to={`/projects/${project.id}/chat`}
      className={[
        "group flex h-full flex-col rounded-2xl border border-border bg-surface p-5 text-left",
        "shadow-sm transition duration-200 hover:-translate-y-0.5 hover:border-brand/40",
        "hover:shadow-md focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none",
      ].join(" ")}
    >
      <h3 className="font-semibold tracking-tight text-text group-hover:text-brand">
        {project.name}
      </h3>
      {project.description !== null ? (
        <p className="mt-1.5 line-clamp-3 text-sm text-text-muted">{project.description}</p>
      ) : (
        <p className="mt-1.5 text-sm text-text-muted italic">No description</p>
      )}
      <span className="mt-4 text-xs text-text-muted">Created {formatDate(project.created_at)}</span>
    </Link>
  );
}
