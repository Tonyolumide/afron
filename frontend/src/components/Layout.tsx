import { Link, NavLink, Outlet } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";

export function PublicLayout() {
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-40 border-b border-ink-200/80 bg-white/90 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
          <Link to="/" className="flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-ink-950 text-sm font-semibold text-white">
              A
            </span>
            <span className="text-sm font-semibold tracking-tight text-ink-950">
              Afron
            </span>
          </Link>
          <nav className="flex items-center gap-2 sm:gap-4">
            <a
              href="#how-it-works"
              className="hidden text-sm text-ink-600 hover:text-ink-950 sm:inline"
            >
              How it works
            </a>
            <a
              href="#stats"
              className="hidden text-sm text-ink-600 hover:text-ink-950 sm:inline"
            >
              Live stats
            </a>
            <a
              href="#get-started"
              className="hidden text-sm text-ink-600 hover:text-ink-950 md:inline"
            >
              Get started
            </a>
            <Link to="/login" className="btn-secondary !py-2">
              Partner login
            </Link>
          </nav>
        </div>
      </header>
      <Outlet />
      <footer className="border-t border-ink-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-col gap-2 px-4 py-10 text-sm text-ink-500 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <p>© {new Date().getFullYear()} Afron — agent compliance & settlement for Africa.</p>
          <p className="text-ink-400">
            Infrastructure for African fintech rails. Not a consumer crypto wallet.
          </p>
        </div>
      </footer>
    </div>
  );
}

export function DashboardLayout() {
  const { user, logout } = useAuth();
  const linkClass = ({ isActive }: { isActive: boolean }) =>
    `rounded-lg px-3 py-2 text-sm font-medium transition ${
      isActive
        ? "bg-ink-100 text-ink-950"
        : "text-ink-600 hover:bg-ink-50 hover:text-ink-950"
    }`;

  return (
    <div className="min-h-screen bg-ink-50">
      <header className="border-b border-ink-200 bg-white">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4 sm:px-6">
          <div className="flex items-center gap-6">
            <Link to="/" className="flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-md bg-ink-950 text-xs font-semibold text-white">
                A
              </span>
              <span className="text-sm font-semibold text-ink-950">
                Afron console
              </span>
            </Link>
            <nav className="hidden items-center gap-1 md:flex">
              <NavLink to="/dashboard" end className={linkClass}>
                Overview
              </NavLink>
              <NavLink to="/dashboard/providers" className={linkClass}>
                Providers
              </NavLink>
              <NavLink to="/dashboard/transactions" className={linkClass}>
                Transactions
              </NavLink>
              <NavLink to="/dashboard/compliance" className={linkClass}>
                Compliance
              </NavLink>
            </nav>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden text-xs text-ink-500 sm:inline">
              {user?.email}
            </span>
            <button type="button" onClick={logout} className="btn-secondary !py-1.5 !text-xs">
              Sign out
            </button>
          </div>
        </div>
        <nav className="flex gap-1 overflow-x-auto border-t border-ink-100 px-4 py-2 md:hidden">
          <NavLink to="/dashboard" end className={linkClass}>
            Overview
          </NavLink>
          <NavLink to="/dashboard/providers" className={linkClass}>
            Providers
          </NavLink>
          <NavLink to="/dashboard/transactions" className={linkClass}>
            Txns
          </NavLink>
          <NavLink to="/dashboard/compliance" className={linkClass}>
            Compliance
          </NavLink>
        </nav>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <Outlet />
      </main>
    </div>
  );
}
