import { useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "../auth/useAuth";
import { LoginForm } from "../components/LoginForm";
import { SignupForm } from "../components/SignupForm";
import { Spinner } from "../components/ui/Spinner";

type Mode = "login" | "signup";

const VALUE_POINTS = [
  "Bring your own documents and keep them yours.",
  "Answers that cite the passage they came from.",
  "Sessions that stay signed in without storing tokens in the browser.",
];

export function AuthPage() {
  const { status } = useAuth();
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [notice, setNotice] = useState<string | null>(null);

  const loginTabRef = useRef<HTMLButtonElement>(null);
  const signupTabRef = useRef<HTMLButtonElement>(null);

  const switchMode = (next: Mode): void => {
    setMode(next);
    setNotice(null);
  };

  // Roving tabindex: only the selected tab is in the tab order, so the pair
  // has to be navigable with the arrow keys.
  const handleTabKeys = (event: KeyboardEvent<HTMLDivElement>): void => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const next: Mode = mode === "login" ? "signup" : "login";
    switchMode(next);
    (next === "login" ? loginTabRef : signupTabRef).current?.focus();
  };

  if (status === "loading") {
    return (
      <div className="flex min-h-screen items-center justify-center bg-bg">
        <Spinner className="size-7 text-text-muted" label="Loading" />
      </div>
    );
  }

  if (status === "authenticated") {
    return <Navigate to="/dashboard" replace />;
  }

  const tabClass = (isActive: boolean): string =>
    [
      "relative z-10 rounded-full px-4 py-2 text-sm font-semibold transition-colors duration-200",
      isActive ? "text-text" : "text-text-muted hover:text-text",
    ].join(" ");

  return (
    <div className="grid min-h-screen bg-bg md:grid-cols-2">
      {/* Brand panel — full height beside the form, a compact band above it
          once the layout collapses to one column under 768px. */}
      <section className="relative isolate overflow-hidden bg-linear-to-br from-hero-from to-hero-to px-6 py-10 text-hero-text md:flex md:flex-col md:justify-between md:px-12 md:py-14">
        <div
          aria-hidden="true"
          className="animate-drift absolute -top-24 -left-20 size-72 rounded-full bg-white/15 blur-3xl"
        />
        <div
          aria-hidden="true"
          className="animate-drift absolute -right-16 bottom-0 size-80 rounded-full bg-white/10 blur-3xl"
          style={{ animationDelay: "-6s" }}
        />

        <div className="relative flex items-center gap-3">
          <span
            aria-hidden="true"
            className="grid size-10 place-items-center rounded-xl bg-white/20 text-lg font-bold backdrop-blur-sm"
          >
            N
          </span>
          <span className="text-lg font-semibold tracking-tight">NewpageChatBot</span>
        </div>

        <div className="relative mt-8 hidden md:block">
          <h1 className="max-w-sm text-4xl leading-tight font-semibold tracking-tight">
            Ask your documents anything.
          </h1>
          <p className="mt-4 max-w-sm text-base text-hero-muted">
            A private assistant for the files your team already has — with the receipts to back
            every answer.
          </p>
          <ul className="mt-8 space-y-3 text-sm text-hero-muted">
            {VALUE_POINTS.map((point) => (
              <li key={point} className="flex items-start gap-2.5">
                <span
                  aria-hidden="true"
                  className="mt-2 size-1.5 shrink-0 rounded-full bg-current"
                />
                <span>{point}</span>
              </li>
            ))}
          </ul>
        </div>

        <p className="relative mt-6 hidden text-xs text-hero-muted md:block">
          Phase 1 — accounts and sign-in. Document search lands next.
        </p>

        {/* The one-liner that survives the collapse to a single column. */}
        <p className="relative mt-3 max-w-sm text-sm text-hero-muted md:hidden">
          Ask your documents anything — with the receipts to back every answer.
        </p>
      </section>

      <main className="flex items-center justify-center px-5 py-10 sm:px-8 md:px-10">
        <div className="w-full max-w-md">
          <div className="rounded-2xl border border-border bg-surface p-6 shadow-lg sm:p-8">
            <h2 className="text-2xl font-semibold tracking-tight text-text">
              {mode === "login" ? "Welcome back" : "Create your account"}
            </h2>
            <p className="mt-1.5 text-sm text-text-muted">
              {mode === "login"
                ? "Sign in to pick up where you left off."
                : "A few seconds now, and your workspace is ready."}
            </p>

            <div
              role="tablist"
              aria-label="Sign in or create an account"
              onKeyDown={handleTabKeys}
              className="relative mt-6 grid grid-cols-2 rounded-full border border-border bg-surface-muted p-1"
            >
              <span
                aria-hidden="true"
                className={[
                  "absolute top-1 bottom-1 left-1 w-[calc(50%-0.25rem)] rounded-full",
                  "bg-surface shadow-sm transition-transform duration-300 ease-out",
                  mode === "signup" ? "translate-x-full" : "translate-x-0",
                ].join(" ")}
              />
              <button
                ref={loginTabRef}
                type="button"
                role="tab"
                id="tab-login"
                aria-selected={mode === "login"}
                aria-controls="auth-panel"
                tabIndex={mode === "login" ? 0 : -1}
                onClick={() => {
                  switchMode("login");
                }}
                className={tabClass(mode === "login")}
              >
                Sign in
              </button>
              <button
                ref={signupTabRef}
                type="button"
                role="tab"
                id="tab-signup"
                aria-selected={mode === "signup"}
                aria-controls="auth-panel"
                tabIndex={mode === "signup" ? 0 : -1}
                onClick={() => {
                  switchMode("signup");
                }}
                className={tabClass(mode === "signup")}
              >
                Create account
              </button>
            </div>

            <div
              id="auth-panel"
              role="tabpanel"
              aria-labelledby={mode === "login" ? "tab-login" : "tab-signup"}
              className="mt-5"
            >
              {mode === "login" ? (
                <LoginForm
                  email={email}
                  onEmailChange={setEmail}
                  notice={notice}
                  onSwitchToSignup={() => {
                    switchMode("signup");
                  }}
                />
              ) : (
                <SignupForm
                  email={email}
                  onEmailChange={setEmail}
                  onSwitchToLogin={() => {
                    switchMode("login");
                  }}
                  onAccountCreated={() => {
                    setMode("login");
                    setNotice("Account created. Please sign in to continue.");
                  }}
                />
              )}
            </div>
          </div>

          <p className="mt-6 text-center text-xs text-text-muted">
            Passwords need at least 12 characters. We never store your session token in the browser.
          </p>
        </div>
      </main>
    </div>
  );
}
