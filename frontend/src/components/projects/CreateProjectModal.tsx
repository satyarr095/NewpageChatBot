import { useId, useState } from "react";
import type { ChangeEvent, FormEvent } from "react";
import { api } from "../../lib/apiClient";
import { toFormError } from "../../lib/formErrors";
import {
  PROJECT_DESCRIPTION_MAX_LENGTH,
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
  /** Called with the created project so the dashboard can show it at once. */
  onCreated: (project: ProjectResponse) => void;
}

export function CreateProjectModal({ open, onClose, onCreated }: CreateProjectModalProps) {
  const descriptionId = useId();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [nameError, setNameError] = useState<string | null>(null);
  const [descriptionError, setDescriptionError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const reset = (): void => {
    setName("");
    setDescription("");
    setNameError(null);
    setDescriptionError(null);
    setFormError(null);
  };

  const handleClose = (): void => {
    if (submitting) return;
    reset();
    onClose();
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();

    const nextNameError = validateProjectName(name);
    const nextDescriptionError = validateProjectDescription(description);
    setNameError(nextNameError);
    setDescriptionError(nextDescriptionError);
    if (nextNameError !== null || nextDescriptionError !== null) return;

    setSubmitting(true);
    setFormError(null);
    try {
      // Trim here too: the server trims anyway, but sending the trimmed value
      // means the optimistic row and the stored row are identical.
      const project = await api.projects.create(name.trim(), description.trim() || null);
      reset();
      onCreated(project);
    } catch (error) {
      const { message, fields } = toFormError(error);
      // Server-side field errors land on the matching input by name.
      setNameError(fields.name ?? null);
      setDescriptionError(fields.description ?? null);
      setFormError(message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title="Create a project"
      description="Projects keep related documents and conversations together."
      dismissible={!submitting}
    >
      <form
        noValidate
        onSubmit={(event) => {
          void handleSubmit(event);
        }}
      >
        {formError !== null ? <Alert className="mb-4">{formError}</Alert> : null}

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
            rows={3}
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

        <div className="mt-5 flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={handleClose} disabled={submitting}>
            Cancel
          </Button>
          <Button type="submit" loading={submitting}>
            {submitting ? "Creating…" : "Create project"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
