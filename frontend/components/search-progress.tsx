import type { SearchProgress as Progress } from "@/lib/types";
import { busy, statusLabel } from "@/lib/search-filters";

const exclusions: Record<string, string> = {
  filters: "фильтры поиска", title_mismatch: "другое направление", title_unknown: "не распознана должность",
  geography: "несовместимые условия", unconfirmed_access: "нужно проверить условия",
  unconfirmed_tasks: "в резюме нет примера задачи",
  qualifications: "недостаточно совпадений по опыту или стеку", below_score: "ниже порога оценки",
  eligibility_filter: "фильтр допуска", expired: "истёк срок", closed: "закрыты",
};

export function exclusionSummary(progress?: Progress) {
  if (progress?.fetched === 0) return "Источники не вернули вакансий.";
  const counts = progress?.selection;
  if (!counts) return "";
  return Object.keys(exclusions).filter(key => counts[key] > 0).sort((a, b) => counts[b] - counts[a])
    .map(key => counts[key] + " — " + exclusions[key]).join(" · ");
}

export function SearchProgress({progress, status, errors = []}: {progress?: Progress; status: string; errors?: string[]}) {
  const events = progress?.events || [];
  if (!progress?.message && !errors.length && !busy(status)) return null;
  return <div className="search-progress">
    <p role="status" aria-live="polite"><strong>{statusLabel[status] || status}</strong> · {progress?.message || "Ожидаем начала поиска…"}</p>
    {Boolean(progress?.total) && <div className="progress-count"><progress max={progress!.total} value={progress?.done || 0}
      aria-label="Прогресс поиска"/> <span>{progress?.done || 0} / {progress!.total}</span></div>}
    {progress?.updated_at && <small>Последняя активность: {new Date(progress.updated_at).toLocaleString("ru-RU")}</small>}
    {progress?.complete === false && <p className="notice">Поиск неполный. Достигнут бюджет, использован неполный кеш или есть ошибка источника.</p>}
    {progress?.stage === "complete" && <p>Загружено с источников: {progress.fetched ?? "—"} · окно поиска: {progress.search_window_days ?? "—"} дн.</p>}
    {progress?.stage === "complete" && progress.fetched === 0 && <p className="notice">Источники не вернули вакансий. Проверьте охват источников ниже.</p>}
    {progress?.selection && <p>Уникальных: {progress.unique_vacancies ?? "—"} · повторов: {progress.duplicates ?? progress.selection.duplicates ?? 0} ·
      неизвестных условий: {progress.selection.unknown_conditions || 0} · неизвестных дат: {progress.unknown_dates || 0} ·
      исключено: {progress.selection.excluded || 0} · фильтры: {progress.selection.filters || 0}.</p>}
    {progress?.selection && progress.fetched !== 0 && <p className="hint">{exclusionSummary(progress)}</p>}
    {progress?.source_diagnostics && <details><summary>Охват источников и причины остановки</summary>
      {Object.entries(progress.source_diagnostics).map(([key, source]) => <div className="criterion" key={key}>
        <strong>{source.company} · {source.provider} · {source.complete ? "завершён" : "неполный"}</strong>
        <p>Страниц: {source.pages ?? "—"} · запросов: {source.requests ?? "—"}{source.cached ? " · кеш" : ""}</p>
        {source.error && <p>{source.error}</p>}{source.stops?.map((stop, i) => <small key={i}>{stop.query} · {stop.reason} · страница {stop.page ?? "—"}</small>)}
      </div>)}</details>}
    {errors.map((error, i) => <p className="notice error" key={i}>{error}</p>)}
    {progress?.integrations && <details><summary>Режимы интеграций</summary>
      {Object.entries(progress.integrations).map(([key, value]) => <p key={key}>{key} · {value.mode} · {value.reason}</p>)}</details>}
    {events.length > 0 && <details open={busy(status)}><summary>Журнал поиска · {events.length} событий</summary>
      <ol className="search-log">{events.map((event, i) => <li key={`${event.at}/${i}`} className={event.level === "error" ? "log-error" : ""}>
        <time dateTime={event.at}>{new Date(event.at).toLocaleTimeString("ru-RU")}</time> {event.message}
      </li>)}</ol></details>}
  </div>;
}
