import { useState } from "react";
import type { SearchDetail, JobResult, Resume, SavedSearch } from "@/lib/types";
import { activeFilters, busy, emptyFilters } from "@/lib/search-filters";
import { AutoApplyButton } from "./application-panel";
import { VacancyReplyLink } from "./vacancy-reply-link";
import { MatchExplanation, OutcomeForm, ScoreRange, VacancyHistory, categoryLabels } from "./match-explanation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

const size = 20;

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
    {jobs.map(job => <SearchJob job={job} key={job.canonical_url}/>)}
    {!jobs.length && <div className="empty-state"><h3>В этой выборке вакансий пока нет</h3>
      <p>Запустите поиск, проверьте подключённые компании или уберите часть фильтров. Режим «Хотя бы один навык» расширяет результаты.</p></div>}
    <Pagination total={total} page={page} setPage={setPage}/>
    {search.result_count > 500 && <p className="hint">Показаны первые 500 результатов выбранной сортировки. Уточните фильтры для остальных.</p>}
  </section>;
}

function SearchJob({job, resume, previous, review}: {job: JobResult; resume?: string; previous?: boolean; review?: boolean}) {
  return <details className="search-result">
      <summary><div><strong>{job.title}</strong><span>{job.company} · {job.location || "Место не указано"}</span>
        {resume && <span>{resume}{previous ? " · предыдущий запуск" : ""}</span>}
        {review && <span>{job.review_reason === "unconfirmed_tasks"
          ? "Навыки совпадают. В резюме не найден пример выполнения этих задач."
          : "Уточните страну, формат работы или часовой пояс."}</span>}</div>
        <ScoreRange score={job.score} min={job.score_min} max={job.score_max}/></summary>
      <p>{job.salary || "Зарплата не указана"} · {job.provider} · Публикация: {job.published_at ? new Date(job.published_at).toLocaleDateString("ru-RU") : "дата неизвестна"}</p>
      {job.updated_at && <small>Обновление источника: {new Date(job.updated_at).toLocaleString("ru-RU")}</small>}
      <a href={job.canonical_url} target="_blank" rel="noreferrer">Открыть вакансию ↗</a>
      {job.application_url && <a href={job.application_url} target="_blank" rel="noreferrer">Открыть отклик ↗</a>}
      {!review && job.provider !== "himalayas" && <AutoApplyButton canonicalUrl={job.canonical_url}/>}
      <VacancyReplyLink job={job}/>
      <p>{job.pool === "unknown_date" ? "Дата публикации неизвестна" : job.pool === "reserve" ? "Резервная вакансия" : "В окне поиска"}</p>
      <small>Обнаружено: {job.discovered_at || "—"} · Проверено: {job.verified_at || "—"} · {job.verification_status || "не проверено"}</small>
      <MatchExplanation value={job.explanation}/><OutcomeForm vacancyId={job.vacancy_id} searchId={job.search_id}/>
      <VacancyHistory vacancyId={job.vacancy_id}/>
      <details><summary>Полное описание</summary><p className="description">{job.description}</p></details>
    </details>;
}

function Pagination({total, page, setPage}: {total: number; page: number; setPage: (page: number) => void}) {
  return total > size && <div className="pagination button-row">
      <button className="button" disabled={!page} onClick={() => setPage(page - 1)}>Назад</button>
      <span>{page * size + 1}–{Math.min((page + 1) * size, total)} из {total}</span>
      <button className="button" disabled={(page + 1) * size >= total} onClick={() => setPage(page + 1)}>Далее</button>
    </div>;
}

type CombinedPage = {items: JobResult[]; total: number; matched: number; review: number; showing_review: boolean};

export function CombinedResults({searches, resumes}: {searches: SavedSearch[]; resumes: Resume[]}) {
  const [selection, setReview] = useState<boolean | null>(null);
  const [page, setPage] = useState(0);
  // Only refresh full cards when a search changes state, not on each progress event.
  const versions = searches.map(s => [s.id, s.completed_at, s.status]);
  const result = useQuery<CombinedPage>({
    queryKey: ["combined-search", versions, selection, page],
    queryFn: () => api(`searches/combined?offset=${page * size}&limit=${size}${selection === null ? "" : `&review=${selection}`}`),
    staleTime: 30_000, retry: false,
  });
  const running = searches.filter(s => busy(s.status)).length;
  const data = result.data;
  const review = selection ?? data?.showing_review ?? false;
  return <section className="panel padded">
    <div className="panel-heading"><div><h2>Вакансии по всем резюме</h2>
      <p>У каждой вакансии указано резюме с лучшим совпадением. Повторы скрыты.</p></div></div>
    <div className="button-row">
      <button className={review ? "button" : "button primary"} aria-pressed={!review}
        onClick={() => {setReview(false); setPage(0);}}>Подходящие{data && ` · ${data.matched}`}</button>
      <button className={review ? "button primary" : "button"} aria-pressed={review}
        onClick={() => {setReview(true); setPage(0);}}>Проверить вручную{data && ` · ${data.review}`}</button>
    </div>
    {review && <p className="notice">Вакансии с частичным совпадением. В карточке указано, что нужно проверить. Автоотклик здесь отключён.</p>}
    {running > 0 && <p role="status">Поисков в работе или очереди — {running}. Список обновится автоматически.</p>}
    {searches.some(s => s.status === "failed") && <p className="notice">Часть поисков завершилась ошибкой. Их прежние результаты отмечены в списке.</p>}
    {result.isPending && <p role="status">Загружаем вакансии…</p>}
    {result.error && <p className="notice error" role="alert">{result.error.message}</p>}
    {data?.items.map(job => <SearchJob key={job.canonical_url} job={job} review={review}
      resume={resumes.find(r => r.id === job.resume_id)?.filename || job.explanation.resume_filename || "Резюме"}
      previous={searches.find(s => s.id === job.search_id)?.status !== "complete"}/>)}
    {data && !data.items.length && (page > 0 ?
      <button className="button" onClick={() => setPage(0)}>Вернуться к первой странице</button> :
      <p>{review ? "Нет вакансий для ручной проверки." : data.review ?
        "Подтверждённых совпадений пока нет. Откройте «Проверить вручную»." : running ?
        "Ждём результаты поиска." : "Совпадений пока нет. Выберите конкретный поиск выше, чтобы проверить источники и причины отсева."}</p>)}
    {data && data.items.length > 0 && <Pagination total={data.total} page={page} setPage={next => {setReview(review); setPage(next);}}/>}
    {searches.some(s => s.result_count > 500) && <p className="hint">В общей выдаче учитываются первые 500 вакансий каждого поиска.</p>}
  </section>;
}
