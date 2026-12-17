"use client";
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { busy } from "@/lib/search-filters";
import type { TopVacancies } from "@/lib/types";
import type { WorkspaceState } from "@/hooks/use-workspace";
import { AutoApplyButton } from "./application-panel";
import { FavoriteButton, VacancyTabs } from "./vacancy-favorites";
import { VacancyReplyLink } from "./vacancy-reply-link";
import { MatchExplanation, OutcomeForm, ScoreRange, VacancyHistory } from "./match-explanation";
import { RegionTabs } from "./vacancy-regions";

export function TopVacanciesView({state: s}: {state: WorkspaceState}) {
  const [page, setPage] = useState(0);
  const [provider, setProvider] = useState("");
  const [region, setRegion] = useState("");
  const [favorites, setFavorites] = useState(false);
  const [saving, setSaving] = useState<string | null>(null);
  const [favoriteError, setFavoriteError] = useState("");
  const client = useQueryClient();
  const refreshing = s.searches.data?.some(search => busy(search.status));
  const data = useQuery<TopVacancies>({queryKey: ["top-vacancies", page, provider, favorites, region],
    queryFn: () => api(`top-vacancies?offset=${page * 20}&limit=20&provider=${provider}&favorites=${favorites}&region=${region}`), retry: false,
    refetchInterval: refreshing ? 2000 : 15000});
  useEffect(() => {
    if (data.data && page > 0 && page * 20 >= data.data.total) setPage(Math.max(0, Math.ceil(data.data.total / 20) - 1));
  }, [data.data, page]);
  async function saveFavorite(id: string, favorite: boolean) {
    setSaving(id); setFavoriteError("");
    try {
      await api(`top-vacancies/${id}/favorite`, "PUT", {favorite});
      await client.invalidateQueries({queryKey: ["top-vacancies"]});
    } catch (error) {setFavoriteError(error instanceof Error ? error.message : "Не удалось сохранить избранное");}
    finally {setSaving(null);}
  }
  return <section className="panel padded">
    <div className="panel-heading top-toolbar">
      <VacancyTabs favorites={favorites} onChange={value => {setFavorites(value); setPage(0);}}/>
      <button className="button primary" disabled={s.pending || refreshing || !s.searches.data?.some(search => search.enabled)}
        onClick={() => void s.action(() => api("discover", "POST"), "Обновление подборки запущено")}>{refreshing ? "Подборка обновляется…" : "Обновить подборку"}</button></div>
    <div className="top-filters">
    <RegionTabs value={region} counts={data.data?.region_counts} total={data.data?.all_count} onChange={value => {setRegion(value); setPage(0);}}/>
    {favoriteError && <p className="notice error" role="alert">{favoriteError}</p>}
    <label><select aria-label="Источник вакансий" value={provider} onChange={event => {setProvider(event.target.value); setPage(0);}}>
      <option value="">Все источники</option><option value="linkedin">LinkedIn</option><option value="himalayas">Himalayas</option></select></label>
    </div>
    {refreshing && <p role="status">Обновляем вакансии…</p>}
    {data.isPending && <p role="status">Загружаем топ вакансий…</p>}
    {data.error && <p className="notice error" role="alert">{data.error.message}</p>}
    {data.data && <><small>Найдено {data.data.total}{!favorites && ` · от ${data.data.min_score} баллов`}</small>
      <div className="top-vacancies">{data.data.items.map(job => <article className="top-vacancy" key={job.id}>
        <div className="panel-heading"><div><h3><a href={job.canonical_url} target="_blank" rel="noreferrer">{job.title} ↗</a></h3>
          <p>{job.company} · {job.location || "Местоположение не указано"}</p></div><div className="button-row">
          <FavoriteButton favorite={job.favorite} disabled={saving !== null} onClick={() => void saveFavorite(job.id, !job.favorite)}/>
          <ScoreRange score={job.score} min={job.score_min} max={job.score_max}/></div></div>
        <small>{job.resume_filename} · {job.provider}{job.published_at && " · " + new Date(job.published_at).toLocaleDateString("ru-RU")}</small>
        {job.eligibility === "rejected" && <p className="notice error">Есть ограничения допуска — проверьте условия вакансии.</p>}
        {job.eligibility === "unknown" && <p className="notice">Уточните условия и право на работу.</p>}
        {job.salary && <p>{job.salary}</p>}
        <details><summary>Оценка и история</summary>
          <small>{job.search_name} · {job.regions?.join(", ")} {job.publication_label}</small>
          {job.verified_at && <small>Проверено {new Date(job.verified_at).toLocaleString("ru-RU")}</small>}
          <MatchExplanation value={job.explanation}/><OutcomeForm vacancyId={job.vacancy_id} searchId={job.search_id}/>
          <VacancyHistory vacancyId={job.vacancy_id}/>
        </details>
        <VacancyReplyLink job={job}/>
        {job.application_url && <a className="button" href={job.application_url} target="_blank" rel="noreferrer">Открыть отклик ↗</a>}
        {job.provider !== "himalayas" && <AutoApplyButton canonicalUrl={job.canonical_url}/>}
      </article>)}</div>
      {!data.data.items.length && <p className="empty-state">{favorites ? "В избранном пока пусто. Нажмите на сердечко у нужной вакансии." : "В подборке пока пусто. Посмотрите все совпадения в разделе «Поиски»."}</p>}
      {data.data.total > 20 && <div className="pagination button-row">
        <button className="button" disabled={page === 0} onClick={() => setPage(value => value - 1)}>Назад</button>
        <span>{page * 20 + 1}–{Math.min((page + 1) * 20, data.data.total)} из {data.data.total}</span>
        <button className="button" disabled={(page + 1) * 20 >= data.data.total} onClick={() => setPage(value => value + 1)}>Далее</button>
      </div>}</>}
    <details><summary>Автопоиск каждые 3 часа · последние запуски</summary>
      {s.searches.data?.map(search => <p key={search.id}>
        <strong>{search.name}</strong> · {search.status}<br/>
        Последний запуск: {search.started_at ? new Date(search.started_at).toLocaleString("ru-RU", {timeZone: "Europe/Moscow"}) : "ещё не запускался"} МСК.
        {" "}Найдено: {search.result_count}.
        {" "}Следующий: {search.next_run_at ? new Date(search.next_run_at).toLocaleString("ru-RU", {timeZone: "Europe/Moscow"}) + " МСК" : "поиск выключен"}.
        {search.progress?.message && <small>{search.progress.message}</small>}
      </p>)}
    </details>
  </section>;
}
