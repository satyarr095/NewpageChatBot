import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { useAuth } from "../auth/useAuth";
import { toFormError } from "../lib/formErrors";
import { validateCurrentPassword, validateEmail } from "../lib/validation";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { FormField } from "./ui/FormField";
import { PasswordToggle } from "./ui/PasswordToggle";

export interface LoginFormProps {
  email: string;
  onEmailChange: (email: string) => void;
  onSwitchToSignup: () => void;
  /** Carried over from a successful signup, e.g. "account created". */
  notice?: string | null;
}

export function LoginForm({
  email,
  onEmailChange,
  onSwitchToSignup,
  notice = null,
}: LoginFormProps) {
  const { login } = useAuth();

  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [emailError, setEmailError] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  const submit = async (): Promise<void> => {
    const nextEmailError = validateEmail(email);
    const nextPasswordError = validateCurrentPassword(password);
    setEmailError(nextEmailError);
    setPasswordError(nextPasswordError);
    setFormError(null);

    if (nextEmailError !== null || nextPasswordError !== null) {
      (nextEmailError !== null ? emailRef : passwordRef).current?.focus();
      return;
    }

    setSubmitting(true);
    try {
      await login(email.trim(), password);
      // On success the auth status flips and <AuthPage> redirects.
    } catch (error) {
      const { message, fields } = toFormError(error);
      setFormError(message);
      if (fields.email !== undefined) setEmailError(fields.email);
      if (fields.password !== undefined) setPasswordError(fields.password);
      if (message !== null) passwordRef.current?.focus();
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    void submit();
  };

  return (
    <form onSubmit={handleSubmit} noValidate className="animate-fade-up">
      {/* Reserved height keeps the fields from jumping when a message appears. */}
      <div className="min-h-16">
        {formError !== null ? (
          <Alert tone="error">{formError}</Alert>
        ) : notice !== null ? (
          <Alert tone="success">{notice}</Alert>
        ) : null}
      </div>

      <div className="space-y-2">
        <FormField
          ref={emailRef}
          id="login-email"
          label="Email address"
          type="email"
          inputMode="email"
          autoComplete="email"
          autoCapitalize="none"
          spellCheck={false}
          required
          value={email}
          error={emailError}
          onChange={(event) => {
            onEmailChange(event.target.value);
            if (emailError !== null) setEmailError(null);
          }}
          onBlur={() => {
            setEmailError(validateEmail(email));
          }}
        />

        <FormField
          ref={passwordRef}
          id="login-password"
          label="Password"
          type={showPassword ? "text" : "password"}
          autoComplete="current-password"
          required
          value={password}
          error={passwordError}
          onChange={(event) => {
            setPassword(event.target.value);
            if (passwordError !== null) setPasswordError(null);
          }}
          onBlur={() => {
            setPasswordError(validateCurrentPassword(password));
          }}
          trailing={
            <PasswordToggle
              visible={showPassword}
              controls="login-password"
              onToggle={() => {
                setShowPassword((visible) => !visible);
              }}
            />
          }
        />
      </div>

      <Button type="submit" fullWidth loading={submitting} className="mt-2">
        {submitting ? "Signing in…" : "Sign in"}
      </Button>

      <p className="mt-5 text-center text-sm text-text-muted">
        New to NewpageChatBot?{" "}
        <button
          type="button"
          onClick={onSwitchToSignup}
          className="rounded font-semibold text-brand underline-offset-4 hover:underline"
        >
          Create an account
        </button>
      </p>
    </form>
  );
}
