"use client";
import {useEffect, useRef, useState, type FormEvent} from "react";
import {ArrowLeft, Ban, CheckCircle2, History, KeyRound, Search, ShieldCheck, UserPlus, Users, X} from "lucide-react";

type User = {id: string; login: string; role: "superadmin" | "user"; enabled: boolean; last_login: string | null};
const actions = {create:"Аккаунт создан", enable:"Доступ восстановлен", disable:"Доступ заблокирован", reset:"Суперадмин сменил пароль", password:"Пользователь сменил пароль"};
type Action = Exclude<keyof typeof actions,"password">;
type Directory = {users: User[]; events: {login: string; action: keyof typeof actions; created_at: string}[]};
type Dialog = {action: "create"} | {action: Exclude<Action,"create">; user: User};
const labels = {create:"Новый аккаунт", enable:"Вернуть доступ", disable:"Заблокировать доступ", reset:"Сменить пароль"};
const endpoint = "/api/backend/admin/accounts";
const date = (value: string) => new Date(value).toLocaleString("ru", {dateStyle:"medium", timeStyle:"short"});

async function request(path = "", body?: object) {
  const res = await fetch(endpoint + path, body ? {
    method: path ? "PUT" : "POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)
  } : {cache:"no-store"});
  if (res.status === 401) location.replace("/login?next=/admin");
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : "Запрос не выполнен. Проверьте соединение.");
  }
  return res.json();
}

function UserDialog({dialog, close}: {dialog: Dialog; close: (updated?: Action) => void}) {
  const modal = useRef<HTMLDialogElement>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const {action} = dialog;
  useEffect(() => { modal.current?.showModal(); }, []);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fields = Object.fromEntries(new FormData(e.currentTarget));
    setBusy(true); setError("");
    try {
      await request(dialog.action === "create" ? "" : "/" + dialog.user.id,
        action === "disable" || action === "enable" ? {enabled: action === "enable"} : fields);
      close(action);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить");
      setBusy(false);
    }
  }
  return <dialog ref={modal} className="account-dialog" aria-labelledby="dialog-title" onCancel={e => {
    e.preventDefault(); if (!busy) close();
  }}>
    <form className="access-form" onSubmit={submit}>
      <header><h2 id="dialog-title">{labels[action]}</h2><button type="button" aria-label="Закрыть" disabled={busy} onClick={() => close()}><X size={20}/></button></header>
      {dialog.action === "create" ? <label>Логин<input name="login" autoComplete="off" required minLength={3} maxLength={64}
        placeholder="Например, alex" autoFocus/></label> : <strong>{dialog.user.login}</strong>}
      {action === "create" || action === "reset" ? <label>Новый пароль<input name="password" type="password" required
          autoComplete="new-password" minLength={12} maxLength={256} placeholder="Минимум 12 символов"/></label> : null}
      <small>{action === "create" ? "Пользователь получит отдельное пространство с пустым профилем." :
        action === "enable" ? "Пользователь снова сможет войти со своим паролем." :
        action === "reset" ? "Текущие сеансы завершатся. Для входа понадобится новый пароль." :
        "Текущие сеансы завершатся. Резюме, вакансии и отклики сохранятся."}</small>
      {error && <div role="alert" className="notice error">{error}</div>}
      <button className="button primary" disabled={busy}>{busy ? "Сохраняем…" : action === "create" ? "Создать аккаунт" : labels[action]}</button>
    </form>
  </dialog>;
}

export default function Admin() {
  const [data, setData] = useState<Directory>();
  const [dialog, open] = useState<Dialog>();
  const [query, search] = useState("");
  const [filter, select] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  async function refresh() {
    setError("");
    try { setData(await request()); }
    catch (err) { setError(err instanceof Error ? err.message : "Не удалось загрузить данные"); }
  }
  useEffect(() => { void refresh(); }, []);
  const users = data?.users || [];
  const active = users.filter(u => u.enabled).length;
  const filters = [
    {title:"Все аккаунты", count:users.length, icon:Users},
    {title:"Активные", count:active, icon:CheckCircle2},
    {title:"Заблокированы", count:users.length - active, icon:Ban},
  ];
  const matches = users.filter(u => (!filter || u.enabled === (filter === 1)) && u.login.toLowerCase().includes(query.trim().toLowerCase()));
  return <main className="admin-page">
    <header><div className="brand"><span/>JobPilot</div><a className="button" href="/"><ArrowLeft size={16}/>К вакансиям</a></header>
    <div className="page-heading"><h1>Аккаунты</h1>
      <button className="button primary" onClick={() => open({action:"create"})}><UserPlus size={17}/>Новый аккаунт</button>
    </div>
    {error && <div className="notice error" role="alert">{error} <button className="text-button" onClick={refresh}>Повторить</button></div>}
    {notice && <div role="status" className="notice">{notice}</div>}
    {!data && !error && <p>Загружаем аккаунты…</p>}
    {data && <>
      <div className="account-filters">{filters.map((f, i) => <button key={i} aria-pressed={filter === i} onClick={() => select(i)}>
        <f.icon size={20}/><strong>{f.count}</strong><span>{f.title}</span>
      </button>)}</div>
      <section className="panel directory">
        <header><h2>Пользователи</h2><label><Search size={16}/><input type="search" aria-label="Поиск по логину"
          value={query} placeholder="Поиск по логину" onChange={e => search(e.target.value)}/></label></header>
        {matches.map(user => <div key={user.id} className="account-row">
          <div className="account-user"><span>{user.role === "superadmin" ? <ShieldCheck size={21}/> : user.login.slice(0,2).toUpperCase()}</span>
            <div><strong>{user.login}</strong><small>{user.role === "superadmin" ? "Вы · Суперадмин" : "Пользователь"}</small></div>
          </div>
          <span className={user.enabled ? "account-on" : "account-off"}>{user.enabled ? "Активен" : "Заблокирован"}</span>
          <small>{user.role === "superadmin" ? "Владелец" : user.last_login ? "Вход " + date(user.last_login) : "Ещё не входил"}</small>
          {user.role === "user" && <div className="button-row">
            <button className="button" onClick={() => open({action:"reset",user})}><KeyRound size={15}/>Пароль</button>
            <button className={"button" + (user.enabled ? " danger" : "")} onClick={() => open({action:user.enabled ? "disable":"enable",user})}>
              {user.enabled ? "Заблокировать" : "Вернуть доступ"}
            </button>
          </div>}
        </div>)}
        {!matches.length && <div className="padded">Нет аккаунтов по этому фильтру</div>}
      </section>
      <section className="panel padded account-events">
        <h2><History size={19}/>Журнал действий</h2>
        {!data.events.length && <small>Здесь появятся изменения аккаунтов и прав доступа.</small>}
        {data.events.map((item,i) => <div key={i}><span>{actions[item.action]} · <strong>{item.login}</strong></span><small>{date(item.created_at)}</small></div>)}
      </section>
    </>}
    {dialog && <UserDialog dialog={dialog} close={action => {
      open(undefined);
      if (action) {
        setNotice(actions[action]); search(""); select(0); void refresh();
      }
    }}/>}
  </main>;
}
