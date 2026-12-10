import { useId, useRef, useState } from "react";
import type { ChangeEvent, FormEvent } from "react";
import { api } from "../../lib/apiClient";
import { toFormError } from "../../lib/formErrors";
import {
  formatBytes,
  PDF_MAX_FILES,
  PDF_MAX_TOTAL_MB,
  PROJECT_DESCRIPTION_MAX_LENGTH,
  validatePdfFiles,
  validateProjectDescription,
  validateProjectName,
} from "../../lib/validation";
import type { ProjectResponse } from "../../types/api";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { FormField } from "../ui/FormField";
import { Modal } from "../ui/Modal";

export interface CreateProjectModalProps {
  open: boolean;
  onClose: () => void;
  onCreated: (project: ProjectResponse) => void;
}

export function CreateProjectModal({ open, onClose, onCreated }: CreateProjectModalProps) {
  const descriptionId = useId();
  const filesId = useId();
  const fileInput = useRef<HTMLInputElement>(null);

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [nameError, setNameError] = useState<string | null>(null);
  const [descriptionError, setDescriptionError] = useState<string | null>(null);
  const [filesError, setFilesError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  /**
   * Set once the project exists but its upload failed. It is what stops a
   * retry from creating a second project: the create step is skipped whenever
   * this holds an id.
   */
  const [createdProject, setCreatedProject] = useState<ProjectResponse | null>(null);

  const reset = (): void => {
    setName("");
    setDescription("");
    setFiles([]);
    setNameError(null);
    setDescriptionError(null);
    setFilesError(null);
    setFormError(null);
    setCreatedProject(null);
    if (fileInput.current !== null) fileInput.current.value = "";
  };

  const handleClose = (): void => {
    if (submitting) return;
    const finished = createdProject;
    reset();
    // The project was created; closing must not pretend it was not.
    if (finished !== null) onCreated(finished);
    else onClose();
  };

  const addFiles = (event: ChangeEvent<HTMLInputElement>): void => {
    const picked = Array.from(event.target.files ?? []);
    if (picked.length === 0) return;
    const next = [...files, ...picked].slice(0, PDF_MAX_FILES);
    setFiles(next);
    setFilesError(validatePdfFiles(next));
    // Clear the input so re-picking the same file still fires a change event.
    event.target.value = "";
  };

  const removeFile = (index: number): void => {
    const next = files.filter((_, i) => i !== index);
    setFiles(next);
    setFilesError(next.length === 0 ? null : validatePdfFiles(next));
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();

    const nextFilesError = validatePdfFiles(files);
    setFilesError(nextFilesError);

    // On a retry the project already exists, so its fields are settled and
    // only the files still need checking.
    if (createdProject === null) {
      const nextNameError = validateProjectName(name);
      const nextDescriptionError = validateProjectDescription(description);
      setNameError(nextNameError);
      setDescriptionError(nextDescriptionError);
      if (nextNameError !== null || nextDescriptionError !== null || nextFilesError !== null) {
        return;
      }
    } else if (nextFilesError !== null) {
      return;
    }

    setSubmitting(true);
    setFormError(null);
    try {
      const project =
        createdProject ?? (await api.projects.create(name.trim(), description.trim() || null));
      // Recorded before the upload: if the upload throws, the retry path must
      // know a project already exists.
      setCreatedProject(project);

      await api.documents.upload(project.id, files);
      reset();
      onCreated(project);
    } catch (error) {
      const { message, fields } = toFormError(error);
      setNameError(fields.name ?? null);
      setDescriptionError(fields.description ?? null);
      setFilesError(fields.files ?? null);
      setFormError(message);
    } finally {
      setSubmitting(false);
    }
  };

  const retrying = createdProject !== null;

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title={retrying ? "Finish uploading" : "Create a project"}
      description={
        retrying
          ? `"${createdProject.name}" was created, but its files did not upload.`
          : "Projects keep related documents and conversations together."
      }
      dismissible={!submitting}
    >
      <form
        noValidate
        onSubmit={(event) => {
          void handleSubmit(event);
        }}
      >
        {formError !== null ? <Alert className="mb-4">{formError}</Alert> : null}

        {!retrying ? (
          <>
            <FormField
              id="project-name"
              name="name"
              label="Project name"
              value={name}
              error={nameError}
              required
              autoFocus
              maxLength={200}
              autoComplete="off"
              onChange={(event: ChangeEvent<HTMLInputElement>) => {
                setName(event.target.value);
                if (nameError !== null) setNameError(null);
              }}
            />

            <div>
              <label htmlFor={descriptionId} className="text-xs font-medium text-text-muted">
                Description <span className="font-normal">(optional)</span>
              </label>
              <textarea
                id={descriptionId}
                name="description"
                rows={2}
                value={description}
                maxLength={PROJECT_DESCRIPTION_MAX_LENGTH}
                aria-invalid={descriptionError !== null}
                className={[
                  "mt-1.5 w-full resize-y rounded-xl border bg-bg px-3.5 py-2.5 text-sm text-text",
                  "outline-none transition placeholder:text-text-muted",
                  "focus:border-brand focus:ring-2 focus:ring-brand/30",
                  descriptionError !== null ? "border-danger" : "border-border",
                ].join(" ")}
                placeholder="What is this project for?"
                onChange={(event) => {
                  setDescription(event.target.value);
                  if (descriptionError !== null) setDescriptionError(null);
                }}
              />
              <div className="min-h-5 pt-1">
                {descriptionError !== null ? (
                  <p className="text-xs text-danger">{descriptionError}</p>
                ) : null}
              </div>
            </div>
          </>
        ) : null}

        <div className="mt-1">
          <label htmlFor={filesId} className="text-xs font-medium text-text-muted">
            PDFs{" "}
            <span className="font-normal">
              (1–{PDF_MAX_FILES}, up to {PDF_MAX_TOTAL_MB} MB total)
            </span>
          </label>
          <input
            ref={fileInput}
            id={filesId}
            type="file"
            accept="application/pdf"
            multiple
            onChange={addFiles}
            className={[
              "mt-1.5 w-full cursor-pointer rounded-xl border bg-bg px-3.5 py-2.5 text-sm text-text-muted",
              "file:mr-3 file:rounded-lg file:border-0 file:bg-surface-muted file:px-3 file:py-1.5",
              "file:text-sm file:font-semibold file:text-text hover:file:bg-border",
              filesError !== null ? "border-danger" : "border-border",
            ].join(" ")}
          />

          {files.length > 0 ? (
            <ul className="mt-2 space-y-1.5">
              {files.map((file, index) => (
                <li
                  key={`${file.name}-${String(index)}`}
                  className="flex items-center justify-between gap-3 rounded-lg border border-border bg-bg px-3 py-2 text-sm"
                >
                  <span className="truncate text-text">{file.name}</span>
                  <span className="flex shrink-0 items-center gap-2">
                    <span className="text-xs text-text-muted">{formatBytes(file.size)}</span>
                    <button
                      type="button"
                      onClick={() => {
                        removeFile(index);
                      }}
                      disabled={submitting}
                      aria-label={`Remove ${file.name}`}
                      className="rounded px-1 text-text-muted transition hover:text-danger focus-visible:ring-2 focus-visible:ring-brand focus-visible:outline-none"
                    >
                      ✕
                    </button>
                  </span>
                </li>
              ))}
            </ul>
          ) : null}

          <div className="min-h-5 pt-1">
            {filesError !== null ? <p className="text-xs text-danger">{filesError}</p> : null}
          </div>
        </div>

        <div className="mt-5 flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={handleClose} disabled={submitting}>
            {retrying ? "Skip for now" : "Cancel"}
          </Button>
          <Button type="submit" loading={submitting}>
            {submitting
              ? retrying
                ? "Uploading…"
                : "Creating…"
              : retrying
                ? "Retry upload"
                : "Create project"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
