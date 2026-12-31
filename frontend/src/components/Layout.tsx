import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import { useAuth } from '../lib/auth';
import SlowStartNotice from './SlowStartNotice';

const NAV = [
  { to: '/', label: 'Dashboard', end: true, icon: '▦' },
  { to: '/new', label: 'New Project', end: false, icon: '＋' },
  { to: '/history', label: 'History', end: false, icon: '◷' },
  { to: '/api-control', label: 'API Control Centre', end: false, icon: '⚙', adminOnly: true },
  { to: '/api-integrations', label: 'API Integrations', end: false, icon: '⚿' },
  { to: '/settings', label: 'Settings', end: false, icon: '☰' },
];

export default function Layout() {
  const { user, signedIn, logout } = useAuth();
  const navigate = useNavigate();

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">N</div>
          <div>
            <div className="brand-name">NOVARYX</div>
            <div className="brand-tag">AI Blueprint Architect</div>
          </div>
        </div>
        <nav className="nav">
          {NAV.filter((n) => !n.adminOnly || user?.role === 'admin').map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
              <span className="nav-icon" aria-hidden>
                {item.icon}
              </span>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-foot">
          {signedIn ? (
            <>
              <div className="who">
                <div className="who-name">{user?.name || 'Account'}</div>
                <div className="who-mail">{user?.email}</div>
                <div className="who-role">{user?.role === 'admin' ? 'Administrator' : 'Member'}</div>
              </div>
              <button
                className="btn btn-ghost btn-sm"
                onClick={() => {
                  logout();
                  navigate('/');
                }}
              >
                Sign out
              </button>
            </>
          ) : (
            <div className="who">
              <div className="who-name">Guest</div>
              <div className="who-mail">No account needed</div>
              <div className="who-role">Sign in only if you want to keep your blueprints</div>
              <div className="who-actions">
                <Link to="/login" className="btn btn-primary btn-sm">
                  Sign in
                </Link>
                <Link to="/login?mode=register" className="btn btn-ghost btn-sm">
                  Create account
                </Link>
              </div>
            </div>
          )}
        </div>
      </aside>
      <main className="main">
        <SlowStartNotice />
        <Outlet />
      </main>
    </div>
  );
}
