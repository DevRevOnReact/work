"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { useQuery } from "@tanstack/react-query";
import type { MatchExplanation as Explanation } from "@/lib/types";

export const categoryLabels: Record<string, string> = {
  priority: "Приоритетная", promising: "Перспективная", clarify: "Нужно уточнить",
  low: "Низкий приоритет", excluded: "Исключена",
};
export function ScoreRange({score, min, max}: {score: number; min?: number; max?: number}) {
  return <span className="score">{min ?? score}{max !== undefined && max !== (min ?? score) ? `–${max}` : ""}<small>/100</small></span>;
}

export function MatchExplanation({value}: {value?: Explanation}) {
  if (!value) return null;
  const resumeUrl = value.active_resume_id ? `/api/backend/resumes/${encodeURIComponent(value.active_resume_id)}/file` : undefined;
  return <div className="match-explanation">
    {value.scoring_status === "stale_profile" && <p className="notice error">Оценка устарела после изменения профиля или резюме. Нужна повторная оценка.</p>}
    {value.source_update && <p className="notice">Условия вакансии изменились. Доступна история изменений.</p>}
    <p><strong>{categoryLabels[value.category || ""] || "Соответствие резюме"}</strong> · {value.category_reason}</p>
    <small>{value.direction} · {value.resume_filename} · {value.scoring_version}</small>
    {value.major_gaps?.map(gap => <p className="notice error" key={gap}>{gap}</p>)}
    {!!value.uncertainties?.length && <details><summary>Что нужно уточнить · {value.uncertainties.length}</summary>
      <ul>{value.uncertainties.map((text, i) => <li key={i}>{text}</li>)}</ul></details>}
    {!!value.top_matches?.length && <details open><summary>Существенные совпадения с опытом</summary>
      {value.top_matches.map((match, i) => <blockquote key={i}><strong>{match.match}</strong><p>{match.resume.quote}</p>
        {resumeUrl && <a href={resumeUrl} target="_blank" rel="noreferrer">Резюме ↗</a>}
        <small>{match.resume.source} · строка {match.resume.line ?? "—"}</small></blockquote>)}</details>}
    <details><summary>Разбор оценки · {value.evaluated_criteria ?? "—"}/10 критериев определены</summary>
      <p>Описание: {value.description_quality?.level || "не определено"}. Баллы и полнота отражают имеющиеся свидетельства.</p>
      <div className="criteria-list">{value.criteria?.map(c => <div className="criterion" key={c.key}>
        <strong>{c.label} · {c.score_min ?? c.score}{c.score_max !== undefined && c.score_max !== (c.score_min ?? c.score) ? `–${c.score_max}` : ""}/{c.max_score ?? 10}</strong>
        <p>{c.reason}</p>{c.needs?.map(need => <small key={need}>Уточнить: {need}</small>)}
        {c.evidence?.map((e, i) => (e.quote || e.resume?.quote) && <blockquote key={i}>{e.quote || e.resume?.quote}</blockquote>)}
      </div>)}</div></details>
    {!!value.constraints?.length && <details><summary>Условия допуска и исходные цитаты</summary>
      {value.constraints.map((c, i) => <div className="criterion" key={i}><strong>{c.category} · {c.status}</strong>
        <p>{c.reason}</p><blockquote>{c.quote || "Условие не указано"}</blockquote><small>Факт профиля: {c.candidate_evidence || "неизвестно"}</small></div>)}</details>}
    {value.blockers?.map(reason => <p className="notice error" key={reason}>{reason}</p>)}
  </div>;
}

export function VacancyHistory({vacancyId}: {vacancyId?: string}) {
  const [open, setOpen] = useState(false);
  const query = useQuery<{id: number; created_at: string; detail: {changes: Record<string, {before: unknown; after: unknown}>}}[]>({
    queryKey: ["vacancy-history", vacancyId], queryFn: () => api(`vacancy-records/${vacancyId}/history`), enabled: open && !!vacancyId});
  if (!vacancyId) return null;
  return <details onToggle={e => setOpen(e.currentTarget.open)}><summary>История условий вакансии</summary>
    {query.data?.map(item => <div className="criterion" key={item.id}><time>{new Date(item.created_at).toLocaleString("ru-RU")}</time>
      {Object.entries(item.detail.changes).map(([key, change]) => <details key={key}><summary>{key}</summary>
        <p>Ранее: {String(change.before ?? "не указано")}</p><p>Теперь: {String(change.after ?? "не указано")}</p></details>)}</div>)}
    {query.data?.length === 0 && <p>Существенных изменений пока нет.</p>}{query.error && <p className="notice error">{query.error.message}</p>}
  </details>;
}

export function OutcomeForm({vacancyId, searchId}: {vacancyId?: string; searchId?: string}) {
  const [status, setStatus] = useState("recruiter_reply");
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);
  if (!vacancyId || !searchId) return null;
  return <details><summary>Зафиксировать результат отклика</summary><form onSubmit={async event => {
    event.preventDefault(); setPending(true); setMessage("");
    try {await api("recruitment-outcomes", "POST", {vacancy_id: vacancyId, search_id: searchId, status}); setMessage("Результат сохранён с резюме и версией оценки");}
    catch (error) {setMessage(error instanceof Error ? error.message : "Не удалось сохранить");}
    finally {setPending(false);}
  }}><label>Результат<select aria-label="Результат" value={status} onChange={e => setStatus(e.target.value)}>
    <option value="applied">Отклик отправлен</option><option value="recruiter_reply">Ответ рекрутера</option>
    <option value="interview">Приглашение на интервью</option><option value="rejected">Отказ</option><option value="offer">Оффер</option>
  </select></label><button className="button" disabled={pending}>Сохранить результат</button><p role="status">{message}</p></form></details>;
}
