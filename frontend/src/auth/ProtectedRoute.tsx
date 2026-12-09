import { Navigate, Outlet } from "react-router-dom";
import { Spinner } from "../components/ui/Spinner";
import { useAuth } from "./useAuth";

/**
 * Guards the authenticated routes.
 *
 * The "loading" branch is essential, not cosmetic: on every reload the
 * in-memory access token is gone and `AuthContext` is still waiting on
 * `/auth/refresh`. Treating that moment as "unauthenticated" would redirect a
 * perfectly valid session back to the login page on each refresh.
 */
export function ProtectedRoute() {
  const { status } = useAuth();

  if (status === "loading") {
    return (
      <div className="flex min-h-screen items-center justify-center bg-bg">
        <div className="flex flex-col items-center gap-3 text-text-muted">
          <Spinner className="size-7" label="Restoring your session" />
          <p className="text-sm">Restoring your session…</p>
        </div>
      </div>
    );
  }

  if (status === "unauthenticated") {
    return <Navigate to="/" replace />;
  }

  return <Outlet />;
}
