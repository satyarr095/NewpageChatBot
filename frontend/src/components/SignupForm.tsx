import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { useAuth } from "../auth/useAuth";
import { toFormError } from "../lib/formErrors";
import {
  validateEmail,
  validateNewPassword,
  validatePasswordConfirmation,
} from "../lib/validation";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { FormField } from "./ui/FormField";
import { PasswordStrength } from "./ui/PasswordStrength";
import { PasswordToggle } from "./ui/PasswordToggle";

export interface SignupFormProps {
  email: string;
  onEmailChange: (email: string) => void;
  onSwitchToLogin: () => void;
  /** Account created, but the automatic sign-in did not go through. */
  onAccountCreated: () => void;
}

export function SignupForm({
  email,
  onEmailChange,
  onSwitchToLogin,
  onAccountCreated,
}: SignupFormProps) {
  const { signup } = useAuth();

  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [emailError, setEmailError] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [confirmationError, setConfirmationError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);
  const confirmationRef = useRef<HTMLInputElement>(null);

  const submit = async (): Promise<void> => {
    const nextEmailError = validateEmail(email);
    const nextPasswordError = validateNewPassword(password);
    const nextConfirmationError = validatePasswordConfirmation(password, confirmation);
    setEmailError(nextEmailError);
    setPasswordError(nextPasswordError);
    setConfirmationError(nextConfirmationError);
    setFormError(null);

    if (nextEmailError !== null) {
      emailRef.current?.focus();
      return;
    }
    if (nextPasswordError !== null) {
      passwordRef.current?.focus();
      return;
    }
    if (nextConfirmationError !== null) {
      confirmationRef.current?.focus();
      return;
    }

    setSubmitting(true);
    try {
      const { signedIn } = await signup(email.trim(), password);
      if (!signedIn) {
        // The account exists; only the follow-up login failed.
        onAccountCreated();
      }
    } catch (error) {
      const { message, fields } = toFormError(error);
      setFormError(message);
      if (fields.email !== undefined) setEmailError(fields.email);
      if (fields.password !== undefined) setPasswordError(fields.password);
      emailRef.current?.focus();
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
      <div className="min-h-16">
        {formError !== null ? <Alert tone="error">{formError}</Alert> : null}
      </div>

      <div className="space-y-2">
        <FormField
          ref={emailRef}
          id="signup-email"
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
          id="signup-password"
          label="Password"
          type={showPassword ? "text" : "password"}
          autoComplete="new-password"
          required
          minLength={12}
          value={password}
          error={passwordError}
          aria-describedby="signup-password-strength"
          onChange={(event) => {
            setPassword(event.target.value);
            if (passwordError !== null) setPasswordError(null);
            if (confirmationError !== null) setConfirmationError(null);
          }}
          onBlur={() => {
            setPasswordError(validateNewPassword(password));
          }}
          trailing={
            <PasswordToggle
              visible={showPassword}
              controls="signup-password"
              onToggle={() => {
                setShowPassword((visible) => !visible);
              }}
            />
          }
        />

        <PasswordStrength id="signup-password-strength" value={password} />

        <FormField
          ref={confirmationRef}
          id="signup-confirm"
          label="Confirm password"
          type={showPassword ? "text" : "password"}
          autoComplete="new-password"
          required
          value={confirmation}
          error={confirmationError}
          onChange={(event) => {
            setConfirmation(event.target.value);
            if (confirmationError !== null) setConfirmationError(null);
          }}
          onBlur={() => {
            setConfirmationError(validatePasswordConfirmation(password, confirmation));
          }}
        />
      </div>

      <Button type="submit" fullWidth loading={submitting} className="mt-2">
        {submitting ? "Creating account…" : "Create account"}
      </Button>

      <p className="mt-5 text-center text-sm text-text-muted">
        Already have an account?{" "}
        <button
          type="button"
          onClick={onSwitchToLogin}
          className="rounded font-semibold text-brand underline-offset-4 hover:underline"
        >
          Sign in
        </button>
      </p>
    </form>
  );
}
