"use client";
import {createContext, useContext, useEffect, useRef, useState, type FormEvent, type ReactNode} from "react";
import {api} from "@/lib/api";
import {usePathname} from "next/navigation";
import {LogOut, ShieldCheck, UserRound, X} from "lucide-react";

type Identity = {id: string; login: string; role: "superadmin" | "user"};
const Account = createContext<Identity | null>(null);
export const useOwner = () => useContext(Account)?.role !== "user";

export function switchAccount(path: string) {
  try {
    sessionStorage.clear();
    localStorage.setItem("jobpilot.session", String(Date.now()));
  } finally { window.location.replace(path); }
}

export function AccountGate({enabled, children}: {enabled: boolean; children: ReactNode}) {
  const path = usePathname();
  const [user, setUser] = useState<Identity>();
  const [error, setError] = useState(false);
  const protect = enabled && !["/login", "/telegram"].includes(path);
  useEffect(() => {
    if (!protect) return;
    let active = true;
    let loaded: string | undefined;
    async function check() {
      try {
        const res = await fetch("/api/backend/account", {cache: "no-store"});
        if (!active) return;
        if (res.status === 401) {
          sessionStorage.clear();
          window.location.replace("/login?next=" + encodeURIComponent(location.pathname + location.search));
          return;
        }
        if (!res.ok) throw new Error();
        const identity: Identity = await res.json();
        if (!active) return;
        if (loaded && loaded !== identity.id) return location.reload();
        loaded = identity.id;
        if (sessionStorage.getItem("jobpilot.id") !== identity.id) {
          const share = sessionStorage.getItem("jobpilot-share");
          sessionStorage.clear();
          sessionStorage.setItem("jobpilot.id", identity.id);
          if (share) sessionStorage.setItem("jobpilot-share", share);
        }
        if (["/admin", "/android"].includes(path) && identity.role !== "superadmin") return window.location.replace("/");
        setUser(identity);
      } catch { if (active) setError(true); }
    }
    function changed(event: StorageEvent) {
      if (event.key === "jobpilot.session") { sessionStorage.clear(); location.replace("/"); }
    }
    function restored(event: PageTransitionEvent) { if (event.persisted) location.reload(); }
    function recheck() { if (!document.hidden) void check(); }
    void check();
    document.addEventListener("visibilitychange", recheck);
    window.addEventListener("storage", changed);
    window.addEventListener("pageshow", restored);
    const timer = window.setInterval(recheck, 60000);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", recheck);
      window.removeEventListener("storage", changed);
      window.removeEventListener("pageshow", restored);
    };
  }, [path, protect]);
  if (!protect) return children;
  if (!user) return <main role="status">{error ? <>Вход недоступен. <button className="text-button" onClick={() => location.reload()}>Повторить</button></> : "Проверяем вход…"}</main>;
  return <Account.Provider value={user}>{children}</Account.Provider>;
}

function MemberAccess({login}: {login: string}) {
  const modal = useRef<HTMLDialogElement>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      await api("account/password", "PUT", Object.fromEntries(new FormData(e.currentTarget)));
      switchAccount("/login");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сменить пароль");
      setBusy(false);
    }
  }
  return <>
    <button className="button" title="Сменить пароль" onClick={() => modal.current?.showModal()}>
      <UserRound size={16}/><span>{login}</span>
    </button>
    <dialog className="account-dialog" ref={modal} aria-label="Сменить пароль" onCancel={e => {
      if (busy) e.preventDefault();
    }} onClose={() => { modal.current?.querySelector("form")?.reset(); setError(""); }}>
      <form className="access-form" onSubmit={submit}>
        <header><h2>Сменить пароль</h2><button aria-label="Закрыть" type="button" disabled={busy} onClick={() => modal.current?.close()}><X size={18}/></button></header>
        <strong>{login}</strong>
        <label>Текущий пароль<input name="current" autoComplete="current-password" type="password" required/></label>
        <label>Новый пароль<input name="password" autoComplete="new-password" type="password" minLength={12} maxLength={256} placeholder="Минимум 12 символов" required/></label>
        <small>После смены пароля войдите заново на всех устройствах.</small>
        {error && <div className="notice error" role="alert">{error}</div>}
        <button className="button primary" disabled={busy}>Сменить пароль</button>
      </form>
    </dialog>
  </>;
}

export function AccountMenu() {
  const user = useContext(Account);
  const [error, setError] = useState(false);
  if (!user) return null;
  async function logout() {
    try {
      if (!(await fetch("/api/auth", {method:"DELETE"})).ok) throw new Error();
      switchAccount("/login");
    } catch { setError(true); }
  }
  return <div className="account-menu">
    {user.role === "superadmin" ? <a className="button" href="/admin"><ShieldCheck size={17}/>Админка</a> :
      <MemberAccess login={user.login}/>}
    <button className="button" title={"Выйти · " + user.login} aria-label="Выйти" onClick={logout}><LogOut size={16}/></button>
    {error && <small role="alert">Не удалось выйти</small>}
  </div>;
}
