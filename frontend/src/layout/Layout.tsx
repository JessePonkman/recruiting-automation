import { Link, NavLink, Outlet } from "react-router";
import { useAuth } from "../auth/AuthProvider";

export function Layout() {
  const { logout } = useAuth();
  return (
    <>
      <header className="app-bar">
        <Link to="/positions" className="brand">
          Recruiting
        </Link>
        <nav aria-label="Main">
          <NavLink to="/positions">Positions</NavLink>
          <NavLink to="/candidates">Candidates</NavLink>
          <NavLink to="/sources">Sources</NavLink>
        </nav>
        <button type="button" onClick={logout}>
          Log out
        </button>
      </header>
      <main>
        <Outlet />
      </main>
    </>
  );
}
