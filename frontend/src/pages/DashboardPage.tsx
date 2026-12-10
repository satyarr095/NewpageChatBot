import { useCallback, useEffect, useState } from "react";
import { useAuth } from "../auth/useAuth";
import { Logo } from "../components/Logo";
import { CreateProjectModal } from "../components/projects/CreateProjectModal";
import { ProjectCard } from "../components/projects/ProjectCard";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { Spinner } from "../components/ui/Spinner";
import { api } from "../lib/apiClient";
import { toFormError } from "../lib/formErrors";
import type { ProjectResponse } from "../types/api";

type LoadState = "loading" | "ready" | "error";

export function DashboardPage() {
  const { user, logout } = useAuth();
  const [signingOut, setSigningOut] = useState(false);
  const [projects, setProjects] = useState<ProjectResponse[]>([]);
  const [state, setState] = useState<LoadState>("loading");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<ProjectResponse | null>(null);

  const handleLogout = (): void => {
    setSigningOut(true);
    void logout().finally(() => {
      setSigningOut(false);
    });
  };

  useEffect(() => {
    // React 19 StrictMode double-invokes mount effects in development. Without
    // the abort this fires two /projects requests and the slower response can
    // land after the component has moved on, writing stale state.
    const controller = new AbortController();

    // No setState before the request: the initial state is already "loading",
    // and the retry handler resets it. Setting it here as well would schedule
    // a render the effect does not need (and eslint's cascading-render rule
    // correctly objects).
    api.projects
      .list(controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setProjects(result);
        setState("ready");
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setLoadError(toFormError(error).message ?? "Could not load your projects.");
        setState("error");
      });

    return () => {
      controller.abort();
    };
  }, [reloadToken]);

  const requestDelete = useCallback((project: ProjectResponse): void => {
    setPendingDelete(project);
  }, []);

  const confirmDelete = useCallback((): void => {
    if (pendingDelete === null) return;
    // Deleting a project destroys its documents and chats as well, and
    // nothing restores them. The dialog says so before anything is sent.
    const project = pendingDelete;
    setDeleteError(null);
    setDeletingId(project.id);
    void api.projects
      .remove(project.id)
      .then(() => {
        setProjects((current) => current.filter((p) => p.id !== project.id));
        setPendingDelete(null);
      })
      .catch((cause: unknown) => {
        setDeleteError(toFormError(cause).message);
        setPendingDelete(null);
      })
      .finally(() => {
        setDeletingId(null);
      });
  }, [pendingDelete]);

  const handleCreated = useCallback((project: ProjectResponse): void => {
    // The POST returns the full row, so prepend it rather than refetching:
    // the list is newest-first, so position 0 is already correct.
    setProjects((current) => [project, ...current]);
    setModalOpen(false);
  }, []);

  return (
    <div className="min-h-screen bg-bg">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-4 px-6 py-5 sm:px-10">
          <div className="flex items-center gap-2.5">
            <Logo className="size-8 shrink-0" />
            <span className="font-semibold tracking-tight text-text">NewpageChatBot</span>
          </div>

          <div className="flex items-center gap-3">
            <span
              className="hidden text-sm text-text-muted sm:inline"
              data-testid="signed-in-email"
            >
              {user?.email ?? ""}
            </span>
            <Button variant="secondary" loading={signingOut} onClick={handleLogout}>
              {signingOut ? "Signing out…" : "Sign out"}
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-6 py-12 sm:px-10">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <h1 className="text-2xl font-semibold tracking-tight text-text">Projects</h1>
          {/* The only action on this page, by design. */}
          <Button
            onClick={() => {
              setModalOpen(true);
            }}
          >
            Create Project
          </Button>
        </div>

        {state === "loading" ? (
          <div className="mt-10 flex items-center gap-2.5 text-sm text-text-muted">
            <Spinner />
            Loading your projects…
          </div>
        ) : null}

        {deleteError !== null ? (
          <div className="mt-6">
            <Alert>{deleteError}</Alert>
          </div>
        ) : null}

        {state === "error" ? (
          <div className="mt-8">
            <Alert>{loadError}</Alert>
            <Button
              variant="secondary"
              className="mt-4"
              onClick={() => {
                setState("loading");
                setLoadError(null);
                setReloadToken((n) => n + 1);
              }}
            >
              Try again
            </Button>
          </div>
        ) : null}

        {state === "ready" && projects.length === 0 ? (
          <div className="animate-fade-up mt-8 rounded-2xl border border-dashed border-border p-10 text-center">
            <h2 className="font-semibold text-text">No projects yet</h2>
            <p className="mx-auto mt-1.5 max-w-sm text-sm text-text-muted">
              Create your first project to get started. Each one keeps its own documents and
              conversations.
            </p>
            <Button
              className="mt-5"
              onClick={() => {
                setModalOpen(true);
              }}
            >
              Create Project
            </Button>
          </div>
        ) : null}

        {state === "ready" && projects.length > 0 ? (
          <ul className="animate-fade-up mt-8 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
            {projects.map((project) => (
              <li key={project.id}>
                <ProjectCard
                  project={project}
                  onDelete={requestDelete}
                  deleting={deletingId === project.id}
                />
              </li>
            ))}
          </ul>
        ) : null}
      </main>

      <CreateProjectModal
        open={modalOpen}
        onClose={() => {
          setModalOpen(false);
        }}
        onCreated={handleCreated}
      />

      <ConfirmDialog
        open={pendingDelete !== null}
        title={pendingDelete !== null ? `Delete "${pendingDelete.name}"?` : "Delete this project?"}
        description="This permanently removes the project along with its uploaded documents and every chat in it. This cannot be undone."
        confirmLabel="Delete"
        loading={deletingId !== null}
        onCancel={() => {
          if (deletingId === null) setPendingDelete(null);
        }}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
