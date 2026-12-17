"use client";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

type Policy = {initial_days: number; repeat_days: number; source_page_budget: number;
  per_query_pages: number; source_request_budget: number; adjacent_backend_enabled: boolean; geography: string[]; queries: Record<string, string[]>};
const names: Record<string, string> = {frontend: "Frontend", fullstack: "Full-stack", applied_ai: "Applied AI", backend: "Python backend"};
function PolicyForm({initial}: {initial: Policy}) {
  const [policy, setPolicy] = useState(initial);
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);
  const client = useQueryClient();
  return <form onSubmit={async e => {
    e.preventDefault(); setPending(true); setMessage("");
    try {await api("search-policy", "PUT", policy); await client.invalidateQueries(); setMessage("Матрица сохранена для следующих запусков");}
    catch (error) {setMessage(error instanceof Error ? error.message : "Ошибка сохранения");}
    finally {setPending(false);}
  }}><p>Короткие запросы обнаруживают вакансии. Содержание описания и выбранного резюме определяет соответствие.</p>
    {Object.entries(names).map(([key, name]) => <label key={key}>{name} · один запрос на строку
      <textarea rows={4} maxLength={4000} value={(policy.queries[key] || []).join("\n")} onChange={e => setPolicy({...policy,
        queries: {...policy.queries, [key]: e.target.value.split("\n")}})}/></label>)}
    <label><input type="checkbox" checked={policy.adjacent_backend_enabled} onChange={e => setPolicy({...policy, adjacent_backend_enabled: e.target.checked})}/>
      Включить смежное направление Python backend</label>
    <label>География API через запятую; * — без ограничения страны<input value={policy.geography.map(v => v || "*").join(", ")}
      onChange={e => setPolicy({...policy, geography: e.target.value.split(",").map(v => v.trim() === "*" ? "" : v.trim())})}/></label>
    <div className="button-row">{([
      ["initial_days", "Первичный поиск, дней", 1, 365], ["repeat_days", "Повторный поиск, дней", 1, 90],
      ["source_page_budget", "Бюджет страниц источника", 1, 150], ["per_query_pages", "Страниц на запрос", 1, 30],
      ["source_request_budget", "Бюджет HTTP-запросов", 1, 150],
    ] as const).map(([key, label, min, max]) => <label key={key}>{label}<input type="number" min={min} max={max}
      value={policy[key]} onChange={e => setPolicy({...policy, [key]: Number(e.target.value)})}/></label>)}</div>
    <button className="button primary" disabled={pending}>Сохранить матрицу поиска</button><p role="status">{message}</p>
  </form>;
}
export function SearchPolicySettings({state: s}: {state: import("@/hooks/use-workspace").WorkspaceState}) {
  const query = useQuery<Policy>({queryKey: ["search-policy"], queryFn: () => api("search-policy")});
  return <details className="panel padded"><summary>Направления, матрица запросов и бюджет поиска</summary>
    <button className="text-button" disabled={s.pending || !s.resumes.data?.length} onClick={() => void s.action(
      () => api("searches/setup", "POST"), "Существующие параметры сохранены.")}>Настроить поиски для всех резюме</button>
    {query.data && <PolicyForm initial={query.data}/>}{query.error && <p className="notice error">{query.error.message}</p>}
  </details>;
}
