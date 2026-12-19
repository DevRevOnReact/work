"use client";
import {useState, type FormEvent} from "react";
import {ArrowRight, Eye, EyeOff} from "lucide-react";
import {switchAccount} from "@/components/account";

export default function Login() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [visible, show] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const body = JSON.stringify(Object.fromEntries(new FormData(e.currentTarget)));
    setBusy(true);
    setError("");
    try {
      const res = await fetch("/api/auth", {method:"POST", headers:{"Content-Type":"application/json"}, body});
      if (res.ok) {
        const next = new URLSearchParams(location.search).get("next") || "/";
        const target = new URL(next, location.origin);
        return switchAccount(target.origin === location.origin ? target.href : "/");
      }
      setError(res.status === 401 ? "Неверный логин или пароль" : res.status === 429 ?
        "Слишком много попыток. Повторите через минуту" : "Не удалось войти. Повторите позже");
    } catch { setError("Проверьте соединение и повторите вход"); }
    finally { setBusy(false); }
  }
  return <main className="login-screen"><form className="panel access-form" onSubmit={submit}>
    <div className="brand"><span/>JobPilot</div>
    <h1>Вход в аккаунт</h1>
    <label>Логин<input name="login" autoComplete="username" required autoFocus/></label>
    <label>Пароль<div className="password-input"><input name="password" autoComplete="current-password" required type={visible ? "text" : "password"}/>
      <button type="button" onClick={() => show(!visible)} aria-label={visible ? "Скрыть пароль" : "Показать пароль"}>{visible ? <EyeOff size={18}/> : <Eye size={18}/>}</button></div></label>
    {error && <div className="notice error" role="alert">{error}</div>}
    <button className="button primary" disabled={busy}>{busy ? "Входим…" : "Войти"}<ArrowRight size={18}/></button>
  </form></main>;
}
