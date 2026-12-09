import { useState } from "react";
import { useAuth } from "../auth/useAuth";
import { Button } from "../components/ui/Button";

function formatTimestamp(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(
    parsed,
  );
}

export function DashboardPage() {
  const { user, logout } = useAuth();
  const [signingOut, setSigningOut] = useState(false);

  const handleLogout = (): void => {
    setSigningOut(true);
    void logout().finally(() => {
      setSigningOut(false);
    });
  };

  const rows: { label: string; value: string }[] = user
    ? [
        { label: "Email", value: user.email },
        { label: "User ID", value: String(user.id) },
        { label: "Status", value: user.is_active ? "Active" : "Inactive" },
        { label: "Member since", value: formatTimestamp(user.created_at) },
      ]
    : [];

  return (
    <div className="min-h-screen bg-bg">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3 px-5 py-4 sm:px-8">
          <div className="flex items-center gap-2.5">
            <span
              aria-hidden="true"
              className="grid size-8 place-items-center rounded-lg bg-linear-to-br from-brand to-brand-strong text-sm font-bold text-on-brand"
            >
              N
            </span>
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

      <main className="mx-auto max-w-4xl px-5 py-10 sm:px-8">
        <h1 className="animate-fade-up text-2xl font-semibold tracking-tight text-text">
          You are signed in
        </h1>
        <p className="mt-2 text-sm text-text-muted sm:hidden">{user?.email ?? ""}</p>

        <section className="animate-fade-up mt-6 rounded-2xl border border-border bg-surface p-6 shadow-sm">
          <h2 className="text-sm font-semibold tracking-wide text-text-muted uppercase">Account</h2>
          <dl className="mt-4 divide-y divide-border">
            {rows.map((row) => (
              <div key={row.label} className="flex flex-wrap justify-between gap-2 py-3 text-sm">
                <dt className="text-text-muted">{row.label}</dt>
                <dd className="font-medium break-all text-text">{row.value}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section className="mt-6 rounded-2xl border border-dashed border-border p-6">
          <h2 className="text-sm font-semibold text-text">What is next</h2>
          <p className="mt-2 text-sm text-text-muted">
            This phase covers accounts and sign-in only. Document upload, retrieval and chat arrive
            in the next slice.
          </p>
        </section>
      </main>
    </div>
  );
}
