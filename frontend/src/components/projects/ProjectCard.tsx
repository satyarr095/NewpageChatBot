import { Link } from "react-router-dom";
import type { ProjectResponse } from "../../types/api";

export interface ProjectCardProps {
  project: ProjectResponse;
  onDelete: (project: ProjectResponse) => void;
  deleting: boolean;
}

function formatDate(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(parsed);
}

/**
 * The whole card is one link rather than a clickable div: keyboard users get
 * it for free, and middle-click and "open in new tab" behave as expected.
 *
 * Delete sits beside that link, not inside it. An interactive element nested
 * in an anchor is invalid HTML, and browsers disagree about which one a click
 * or an Enter press belongs to -- the last thing a destructive control should
 * be unsure about.
 */
export function ProjectCard({ project, onDelete, deleting }: ProjectCardProps) {
  return (
    <div className="relative h-full">
      <Link
        to={`/projects/${project.id}/chat`}
        className={[
          "group flex h-full flex-col rounded-2xl border border-border bg-surface p-6 pr-14 text-left",
          "shadow-sm transition duration-200 hover:-translate-y-0.5 hover:border-brand/40",
          "hover:shadow-md focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none",
          deleting ? "pointer-events-none opacity-50" : "",
        ].join(" ")}
      >
        <h3 className="font-semibold tracking-tight text-text group-hover:text-brand">
          {project.name}
        </h3>
        {project.description !== null ? (
          <p className="mt-2.5 line-clamp-3 text-sm text-text-muted">{project.description}</p>
        ) : (
          <p className="mt-2.5 text-sm text-text-muted italic">No description</p>
        )}
        <span className="mt-5 text-xs text-text-muted">
          Created {formatDate(project.created_at)}
        </span>
      </Link>
      <button
        type="button"
        onClick={() => {
          onDelete(project);
        }}
        disabled={deleting}
        aria-label={`Delete project: ${project.name}`}
        title="Delete project"
        // Visible at rest, not only on hover: a control nobody can find is a
        // control that does not exist, and this one has no other entry point.
        className={[
          "absolute top-4 right-4 rounded-lg px-2.5 py-1.5 text-base",
          "text-text-muted opacity-70 transition",
          "hover:bg-danger/10 hover:text-danger hover:opacity-100",
          "focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-brand",
          "focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-40",
        ].join(" ")}
      >
        {deleting ? "…" : "✕"}
      </button>
    </div>
  );
}
