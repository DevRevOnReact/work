import { useState } from "react";
import type { SearchDetail } from "@/lib/types";
import { activeFilters, emptyFilters } from "@/lib/search-filters";
import { AutoApplyButton } from "./application-panel";
import { VacancyReplyLink } from "./vacancy-reply-link";
import { MatchExplanation, OutcomeForm, ScoreRange, VacancyHistory, categoryLabels } from "./match-explanation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { JobResult } from "@/lib/types";

export function SearchResults({search, filename}: {search: SearchDetail; filename: string}) {
  const [page, setPage] = useState(0);
  const [archive, setArchive] = useState(false);
  const [category, setCategory] = useState("");
  const [pool, setPool] = useState("");
  const [actionMessage, setActionMessage] = useState("");
  const [rechecking, setRechecking] = useState(false);
  const client = useQueryClient();
  const stored = useQuery<{items: JobResult[]; total: number}>({queryKey: ["assessments", search.id, category, pool, page],
    queryFn: () => api(`searches/${search.id}/assessments?category=${category}&pool=${pool}&offset=${page * 20}`), enabled: archive});
  const size = 20;
  const jobs = archive ? stored.data?.items || [] : search.results.slice(page * size, (page + 1) * size);
  const total = archive ? stored.data?.total || 0 : search.results.length;
  return <section className="panel padded"><div className="panel-heading"><div>
    <h2>{search.name}</h2><p>{filename} · {search.result_count} вакансий</p></div>
    <span className="badge purple">Соответствие резюме</span></div>
    <div className="button-row"><button className="button" onClick={() => {setArchive(v => !v); setPage(0);}}>
      {archive ? "Текущие результаты" : "Все сохранённые, резервные и исключённые"}</button>
      <button className="button" disabled={rechecking} onClick={async () => {
        setRechecking(true); setActionMessage("");
        try {const result = await api<{status?: string}>(`searches/${search.id}/reevaluate`, "POST"); await client.invalidateQueries();
          setActionMessage(result.status === "queued" ? "Переоценка запущена в фоне; прогресс появится в поиске" : "Сохранённые вакансии переоценены по текущему профилю");}
        catch (error) {setActionMessage(error instanceof Error ? error.message : "Ошибка переоценки");}
        finally {setRechecking(false);}
      }}>Переоценить сохранённые</button></div>
    <p role="status">{actionMessage}</p>
    {archive && <div className="button-row"><label>Категория<select aria-label="Категория" value={category} onChange={e => {setCategory(e.target.value); setPage(0);}}>
      <option value="">Все категории</option>{Object.entries(categoryLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select></label><label>Даты<select value={pool} onChange={e => {setPool(e.target.value); setPage(0);}}>
      <option value="">Все даты</option><option value="active">В окне поиска</option><option value="unknown_date">Дата публикации неизвестна</option>
      <option value="reserve">Резервные</option></select></label></div>}
    {stored.error && archive && <p className="notice error">{stored.error.message}</p>}
    <div className="tags">{activeFilters({...emptyFilters, ...search.filters}).map(item =>
      <span className="filter-chip" key={item.key}>{item.label}</span>)}</div>
    {search.status === "failed" && <p className="notice error">Обновление не удалось. Ниже сохранены результаты предыдущего успешного запуска.</p>}
    {["queued", "running"].includes(search.status) && <p role="status">Поиск обновляется. Ниже сохранены результаты предыдущего запуска.</p>}
    {jobs.map(job => <details className="search-result" key={job.canonical_url}>
      <summary><div><strong>{job.title}</strong><span>{job.company} · {job.location || "Место не указано"}</span></div>
        <ScoreRange score={job.score} min={job.score_min} max={job.score_max}/></summary>
      <p>{job.salary || "Зарплата не указана"} · {job.provider} · Публикация: {job.published_at ? new Date(job.published_at).toLocaleDateString("ru-RU") : "дата неизвестна"}</p>
      {job.updated_at && <small>Обновление источника: {new Date(job.updated_at).toLocaleString("ru-RU")}</small>}
      <a href={job.canonical_url} target="_blank" rel="noreferrer">Открыть вакансию ↗</a>
      {job.application_url && <a href={job.application_url} target="_blank" rel="noreferrer">Открыть отклик ↗</a>}
      {job.provider !== "himalayas" && <AutoApplyButton canonicalUrl={job.canonical_url}/>}
      <VacancyReplyLink job={job}/>
      <p>{job.pool === "unknown_date" ? "Дата публикации неизвестна" : job.pool === "reserve" ? "Резервная вакансия" : "В окне поиска"}</p>
      <small>Обнаружено: {job.discovered_at || "—"} · Проверено: {job.verified_at || "—"} · {job.verification_status || "не проверено"}</small>
      <MatchExplanation value={job.explanation}/><OutcomeForm vacancyId={job.vacancy_id} searchId={job.search_id}/>
      <VacancyHistory vacancyId={job.vacancy_id}/>
      <details><summary>Полное описание</summary><p className="description">{job.description}</p></details>
    </details>)}
    {!jobs.length && <div className="empty-state"><h3>В этой выборке вакансий пока нет</h3>
      <p>Запустите поиск, проверьте подключённые компании или уберите часть фильтров. Режим «Хотя бы один навык» расширяет результаты.</p></div>}
    {total > size && <div className="pagination button-row">
      <button className="button" disabled={!page} onClick={() => setPage(v => v - 1)}>Назад</button>
      <span>{page * size + 1}–{Math.min((page + 1) * size, total)} из {total}</span>
      <button className="button" disabled={(page + 1) * size >= total} onClick={() => setPage(v => v + 1)}>Далее</button>
    </div>}
    {search.result_count > 500 && <p className="hint">Показаны первые 500 результатов выбранной сортировки. Уточните фильтры для остальных.</p>}
  </section>;
}
