import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/barlow/400.css";
import "@fontsource/barlow/500.css";
import "@fontsource/barlow/600.css";
import "@fontsource/barlow-semi-condensed/600.css";
import "./styles.css";
import { api, hasToken, setToken } from "./api";
import { useLoad } from "./components/ui";
import Login from "./pages/Login";
import Landing from "./landing/Landing";
import Overview from "./pages/Overview";
import Alerts from "./pages/Alerts";
import AlertDetail from "./pages/AlertDetail";
import Cases from "./pages/Cases";
import CaseDetail from "./pages/CaseDetail";
import Imports from "./pages/Imports";
import Federation from "./pages/Federation";
import Rules from "./pages/Rules";
import Audit from "./pages/Audit";
import Admin from "./pages/Admin";
import Profile from "./pages/Profile";
import MyWork from "./pages/MyWork";
import Validation from "./pages/Validation";
import Guide from "./pages/Guide";

export type Me = {
  user_id: string;
  email: string;
  full_name: string;
  role: string;
  permissions: string[];
  operators: { operator_id: string; company_name: string }[];
};

function useHash() {
  const [hash, setHash] = useState(window.location.hash || "#/");
  useEffect(() => {
    const f = () => setHash(window.location.hash || "#/");
    window.addEventListener("hashchange", f);
    return () => window.removeEventListener("hashchange", f);
  }, []);
  return hash.slice(1);
}

type NavItem = { href: string; label: string; perm?: string };
const NAV_GROUPS: { heading: string | null; items: NavItem[] }[] = [
  { heading: null, items: [{ href: "/welcome", label: "Home page" }] },
  { heading: "Workspace", items: [{ href: "/", label: "Overview" }, { href: "/work", label: "My work" }, { href: "/imports", label: "Data imports" }] },
  { heading: "Operations", items: [{ href: "/alerts", label: "Alerts" }, { href: "/cases", label: "Cases" }] },
  { heading: "Intelligence", items: [{ href: "/federation", label: "Federated learning" }, { href: "/validation", label: "Validation" }] },
  {
    heading: "Governance",
    items: [
      { href: "/audit", label: "Evidence & audit" }, { href: "/rules", label: "Safety rules" },
      { href: "/guide", label: "Guide" }, { href: "/admin", label: "Administration", perm: "users" },
    ],
  },
];

function App() {
  const path = useHash();
  const [authed, setAuthed] = useState(hasToken());
  const [menuOpen, setMenuOpen] = useState(false);
  useEffect(() => { setMenuOpen(false); }, [path]);
  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setMenuOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menuOpen]);
  const { data: me } = useLoad<Me>(authed ? "/me" : null, [authed]);
  const { data: notes, reload } = useLoad<any[]>(authed ? "/notifications" : null, [authed, path]);
  const { data: work } = useLoad<any>(authed ? "/my-work" : null, [authed, path]);

  if (path === "/welcome" || (!authed && path === "/")) return <Landing signedIn={authed} />;
  if (!authed || path === "/login") return <Login onDone={() => { setAuthed(true); window.location.hash = "#/"; }} />;
  if (!me) return <div className="empty">Loading…</div>;

  const unread = (notes || []).filter((n) => !n.read_at).length;
  const seg = path.split("/").filter(Boolean);
  let page;
  if (seg[0] === "alerts" && seg[1]) page = <AlertDetail id={seg[1]} me={me} />;
  else if (seg[0] === "alerts") page = <Alerts />;
  else if (seg[0] === "cases" && seg[1]) page = <CaseDetail id={seg[1]} me={me} />;
  else if (seg[0] === "cases") page = <Cases notes={notes || []} onRead={async () => { await api.post("/notifications/read-all"); reload(); }} />;
  else if (seg[0] === "imports") page = <Imports me={me} />;
  else if (seg[0] === "federation") page = <Federation me={me} />;
  else if (seg[0] === "rules") page = <Rules me={me} />;
  else if (seg[0] === "audit") page = <Audit />;
  else if (seg[0] === "admin" && me.permissions.includes("users")) page = <Admin me={me} />;
  else if (seg[0] === "profile") page = <Profile me={me} />;
  else if (seg[0] === "work") page = <MyWork me={me} />;
  else if (seg[0] === "validation") page = <Validation me={me} />;
  else if (seg[0] === "guide") page = <Guide />;
  else page = <Overview me={me} />;

  return (
    <div className={`shell${menuOpen ? " menu-open" : ""}`}>
      <header className="mobile-bar">
        <button type="button" className="menu-btn" aria-label={menuOpen ? "Close menu" : "Open menu"} aria-expanded={menuOpen} aria-controls="main-nav"
          onClick={() => setMenuOpen((o) => !o)}>
          <svg viewBox="0 0 24 24" aria-hidden="true">
            {menuOpen
              ? <path d="M6 6 L18 18 M18 6 L6 18" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
              : <path d="M4 7 H20 M4 12 H20 M4 17 H20" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />}
          </svg>
          {!menuOpen && unread + (work?.total || 0) > 0 && <span className="dot" aria-hidden="true" />}
        </button>
        <a className="mobile-brand" href="#/welcome">PAF-CPS</a>
      </header>
      <div className="scrim" onClick={() => setMenuOpen(false)} aria-hidden="true" />
      <nav className="side" id="main-nav" aria-label="Main">
        <a className="brand" href="#/welcome" aria-label="PAF-CPS home page">
          <svg viewBox="0 0 28 28" aria-hidden="true">
            <path d="M2 20 H9 L12 8 L16 22 L19 14 H26" fill="none" stroke="#d4a93a" strokeWidth="2.4" strokeLinejoin="round" strokeLinecap="round" />
          </svg>
          <span><b>PAF-CPS</b><span>Cyber-physical security</span></span>
        </a>
        {NAV_GROUPS.map((g) => {
          const items = g.items.filter((it) => !it.perm || me.permissions.includes(it.perm));
          if (!items.length) return null;
          return (
            <div key={g.heading ?? "top"} className="nav-group" role="group" aria-label={g.heading ?? "Home"}>
              {g.heading && <div className="nav-heading">{g.heading}</div>}
              {items.map(({ href, label }) => (
                <a key={href} href={`#${href}`} aria-current={(href === "/" ? path === "/" : path.startsWith(href)) ? "page" : undefined}
                  className={(href === "/" ? path === "/" : path.startsWith(href)) ? "on" : ""}>
                  {label}
                  {href === "/work" && work?.total > 0 && <span className="count">{work.total}</span>}
                  {href === "/cases" && unread > 0 && <span className="count">{unread}</span>}
                </a>
              ))}
            </div>
          );
        })}
        <div className="foot">
          <b>{me.full_name}</b>
          {me.role} · {me.operators.length} operator{me.operators.length === 1 ? "" : "s"}
          <div className="row" style={{ marginTop: 8, gap: 14 }}>
            <a href="#/profile" style={{ padding: 0 }}>Profile</a>
            <a href="#/" onClick={() => { setToken(null); setAuthed(false); }} style={{ padding: 0 }}>Sign out</a>
          </div>
        </div>
      </nav>
      <main className="main">
        <div className="banner">
          Prototype on synthetic data. Recommendation-only: PAF-CPS records decisions and actions taken by people; it sends no commands to equipment.
        </div>
        {page}
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
