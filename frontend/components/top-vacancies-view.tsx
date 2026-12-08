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
  const notification = useQuery<{telegram: boolean; telegram_counts: Record<string, number>; last_error: string | null}>({
    queryKey: ["notifications/status"], queryFn: () => api("notifications/status"), retry: false, refetchInterval: 15000});
  return <section className="panel padded">
    <details><summary>Автопоиск каждые 3 часа · последние запуски</summary>
      {s.searches.data?.map(search => <p key={search.id}>
        <strong>{search.name}</strong> · {search.status}<br/>
        Последний запуск: {search.started_at ? new Date(search.started_at).toLocaleString("ru-RU", {timeZone: "Europe/Moscow"}) : "ещё не запускался"} МСК.
        {" "}Найдено: {search.result_count}.
        {" "}Следующий: {search.next_run_at ? new Date(search.next_run_at).toLocaleString("ru-RU", {timeZone: "Europe/Moscow"}) + " МСК" : "поиск выключен"}.
        {search.progress?.message && <small>{search.progress.message}</small>}
      </p>)}
    </details>
    <div className="panel-heading"><div><h2>Подборка по десяти критериям</h2>
      <p>Приоритетные, перспективные и требующие уточнения. Каждая оценка относится к одному выбранному резюме.</p></div>
      <button className="button primary" disabled={s.pending || refreshing || !s.searches.data?.some(search => search.enabled)}
        onClick={() => void s.action(() => api("discover", "POST"), "Обновление подборки запущено")}>{refreshing ? "Подборка обновляется…" : "Обновить подборку"}</button></div>
    <p className="hint">Новые подходящие вакансии отправляются в Telegram отдельными сообщениями с полной ссылкой. Одна вакансия не дублируется между поисками.</p>
    <VacancyTabs favorites={favorites} onChange={value => {setFavorites(value); setPage(0);}}/>
    <RegionTabs value={region} counts={data.data?.region_counts} total={data.data?.all_count} onChange={value => {setRegion(value); setPage(0);}}/>
    <p className="hint">Регион указан по географии вакансии и не подтверждает допуск к работе. Мультирегиональные вакансии могут быть в нескольких разделах; worldwide и неуточнённая география — OTHER.</p>
    <p className="hint">В подборку проходят совпадающие роль, основной стек и задачи с подтверждённой географией удалённой работы. Для проверенных вакансий Himalayas без даты публикации окно считается от первого обнаружения. Избранные вакансии сохраняются после окна поиска.</p>
    {favoriteError && <p className="notice error" role="alert">{favoriteError}</p>}
    <label>Источник вакансий<select value={provider} onChange={event => {setProvider(event.target.value); setPage(0);}}>
      <option value="">Все источники</option><option value="linkedin">LinkedIn</option><option value="himalayas">Himalayas</option></select></label>
    {provider === "linkedin" && <p className="hint">Публичная выдача LinkedIn может быть неполной. Подборка использует проверенную дату публикации, категории и диапазоны соответствия резюме.</p>}
    {notification.data && <p role="status">Telegram: {notification.data.telegram ? `подключён · отправлено ${notification.data.telegram_counts?.sent || 0} · в очереди ${notification.data.telegram_counts?.pending || 0}` : "не настроен"}</p>}
    {notification.error && <p className="notice error">Не удалось проверить состояние Telegram: {notification.error.message}</p>}
    {notification.data?.last_error && <p className="notice error">Ошибка уведомлений: {notification.data.last_error}</p>}
    {refreshing && <p role="status">Проверяем источники и обновляем оценки. Подборка появится автоматически; подробные этапы доступны в «Поиски».</p>}
    {data.isPending && <p role="status">Загружаем топ вакансий…</p>}
    {data.error && <p className="notice error" role="alert">{data.error.message}</p>}
    {data.data && <><p>Найдено: {data.data.total} · {favorites ? "избранное без ограничения срока" : `последние ${data.data.window_hours} часа и избранное`} · оценка ≥ {data.data.min_score}</p>
      <div className="top-vacancies">{data.data.items.map(job => <article className="top-vacancy" key={job.id}>
        <div className="panel-heading"><div><h3><a href={job.canonical_url} target="_blank" rel="noreferrer">{job.title} ↗</a></h3>
          <p>{job.company} · {job.location || "Местоположение не указано"}</p></div><div className="button-row">
          <FavoriteButton favorite={job.favorite} disabled={saving !== null} onClick={() => void saveFavorite(job.id, !job.favorite)}/>
          <ScoreRange score={job.score} min={job.score_min} max={job.score_max}/></div></div>
        <small>{job.publication_label ? `LinkedIn: ${job.publication_label} (на момент проверки; время оценочное)` : job.published_at ? <>Опубликовано {new Date(job.published_at).toLocaleString("ru-RU", {timeZone: "Europe/Moscow"})} (Москва)</> : <>Дата публикации неизвестна{job.updated_at ? ` · обновлено на источнике ${new Date(job.updated_at).toLocaleString("ru-RU", {timeZone: "Europe/Moscow"})} (Москва)` : ""}</>} · {job.provider}</small>
        <small>Оценка по резюме: {job.resume_filename} · {job.search_name}</small>
        {job.regions?.length && <div className="tags">{job.regions.map(value => <span key={value} className="filter-chip">{value}</span>)}</div>}
        {job.eligibility === "rejected" && <p className="notice error">Есть ограничения допуска — проверьте условия вакансии.</p>}
        {job.eligibility === "unknown" && <p className="notice">Есть условия, которые нужно уточнить. Доступность и право на работу остаются неподтверждёнными.</p>}
        {job.salary && <p>{job.salary}</p>}
        <small>Обнаружено: {job.discovered_at || "—"} · Проверено: {job.verified_at || "—"} · {job.verification_status || "не проверено"}</small>
        <MatchExplanation value={job.explanation}/><OutcomeForm vacancyId={job.vacancy_id} searchId={job.search_id}/>
        <VacancyHistory vacancyId={job.vacancy_id}/>
        <VacancyReplyLink job={job}/>
        <a className="button" href={job.canonical_url} target="_blank" rel="noreferrer">Открыть вакансию ↗</a>
        {job.application_url && <a className="button" href={job.application_url} target="_blank" rel="noreferrer">Открыть отклик ↗</a>}
        {job.provider !== "himalayas" && <AutoApplyButton canonicalUrl={job.canonical_url}/>}
      </article>)}</div>
      {!data.data.items.length && <p className="empty-state">{favorites ? "В избранном пока пусто. Нажмите на сердечко у нужной вакансии." : "Пока нет вакансий с оценкой от 70, прошедших проверку роли, основного стека, задач и географии. Автопоиск продолжает работать каждые 3 часа; причины отказа доступны в архиве оценок поиска."}</p>}
      {data.data.total > 20 && <div className="pagination button-row">
        <button className="button" disabled={page === 0} onClick={() => setPage(value => value - 1)}>Назад</button>
        <span>{page * 20 + 1}–{Math.min((page + 1) * 20, data.data.total)} из {data.data.total}</span>
        <button className="button" disabled={(page + 1) * 20 >= data.data.total} onClick={() => setPage(value => value + 1)}>Далее</button>
      </div>}</>}
  </section>;
}
