import { Link, Outlet } from "react-router";

import { ApiStatus } from "@/components/ApiStatus";
import { useLogout } from "@/hooks/useAuth";
import type { LiveState } from "@/hooks/useLiveEvents";
import { LOGIN_URL } from "@/services/auth";
import { isGuest, type Me } from "@/types/auth";

export function Layout({ me, live }: { me: Me; live: LiveState }) {
  const logout = useLogout();
  return (
    <div className="app">
      <header className="topbar">
        <Link to="/" className="brand">
          Faultline
        </Link>
        <nav className="nav">
          <Link to="/">Incidents</Link>
          {me.demo_enabled && <Link to="/break">Break it</Link>}
          <Link to="/costs">₹0 costs</Link>
        </nav>
        <span className={`live live-${live}`} title="Live updates">
          {live}
        </span>
        <span className="spacer" />
        <ApiStatus />
        {isGuest(me) ? (
          <a className="button small" href={LOGIN_URL}>
            Sign in
          </a>
        ) : (
          <span className="user">{me.user.login}</span>
        )}
        {me.auth_mode === "github" && !isGuest(me) && (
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
