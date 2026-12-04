import { Link, Outlet } from "react-router";

import { ApiStatus } from "@/components/ApiStatus";
import { useLogout } from "@/hooks/useAuth";
import type { LiveState } from "@/hooks/useLiveEvents";
import type { Me } from "@/types/auth";

export function Layout({ me, live }: { me: Me; live: LiveState }) {
  const logout = useLogout();
  return (
    <div className="app">
      <header className="topbar">
        <Link to="/" className="brand">
          Faultline
        </Link>
        <span className={`live live-${live}`} title="Live updates">
          {live}
        </span>
        <span className="spacer" />
        <ApiStatus />
        <span className="user">{me.user.login}</span>
        {me.auth_mode === "github" && (
          <button
            type="button"
            className="link"
            onClick={() => {
              logout.mutate();
            }}
          >
            Sign out
          </button>
        )}
      </header>
      <main>
        <Outlet />
      </main>
    </div>
  );
}
