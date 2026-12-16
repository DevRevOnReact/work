import { useState } from "react";
import { api } from "@/lib/api";
import { busy, statusLabel } from "@/lib/search-filters";
import type { SavedSearch } from "@/lib/types";
import type { WorkspaceState } from "@/hooks/use-workspace";
import { SearchEditor } from "./search-editor";
import { SearchResults, CombinedResults } from "./search-results";
import { SearchProgress, exclusionSummary } from "./search-progress";
import { SearchPolicySettings } from "./search-policy-settings";

export function SearchesView({state: s}: {state: WorkspaceState}) {
  const [report, setReport] = useState("");
  async function runAll() {
    setReport("");
    await s.action(async () => {
      const r = await api<{covered:number; total:number; queued:number; busy:number; failed:number; skipped:string[]}>(
        "searches/run-all", "POST");
      s.setEditing(false);
      s.setSelected("combined");
      setReport(`Охвачено резюме: ${r.covered} из ${r.total}. Новых запусков: ${r.queued}. Уже выполнялись: ${r.busy}.`
        + (r.failed ? ` Ошибок запуска: ${r.failed}.` : "")
        + (r.skipped.length ? " Пропущены: " + r.skipped.join(", ") : ""));
    }, "");
  }
  return <>
    <section className="panel padded"><div className="panel-heading"><div><h2>Ваши поиски</h2>
      <p>Автопоиск каждые 3 часа. После пустой выдачи поиск повторно проверяет расширенный период.</p></div>
      <div className="button-row">
      <button className="button primary" disabled={s.pending || !s.resumes.data?.length}
        onClick={() => void runAll()}>Искать по всем резюме</button>
      <button className="button" onClick={() => {s.setSelected(null); s.setEditing(true);}}>Новый поиск</button></div></div>
      <p className="hint">Общий запуск включает ручные поиски. Выберите поиск ниже, чтобы посмотреть его настройки и ход работы.</p>
      {Boolean(s.searches.data?.length) && <button className={s.combined ? "button primary" : "button"}
        aria-pressed={s.combined} onClick={() => {s.setSelected("combined"); s.setEditing(false);}}>Все резюме</button>}
      {report && <p role="status">{report}</p>}
      <button className="text-button" disabled={s.pending || !s.resumes.data?.length} onClick={() => void s.action(
        () => api("searches/setup", "POST"), "Поиски для резюме настроены. Существующие параметры сохранены.")}>Настроить поиски для всех резюме</button>
      {s.searches.error && <p className="notice error" role="alert">{s.searches.error.message}</p>}
      {s.searches.isPending && <p role="status">Загружаем поиски…</p>}
      {s.searches.data?.map(search => <div className={`resume-row search-row ${s.current?.id === search.id ? "selected" : ""}`} key={search.id}>
        <div><button className="text-button" aria-pressed={s.current?.id === search.id} onClick={() => {s.setSelected(search.id); s.setEditing(false);}}>{search.name}</button>
          <small>{s.resumes.data?.find(r => r.id === search.resume_id)?.filename} · {search.enabled ? "Каждые 3 часа" : "Ручной запуск"} · {statusLabel[search.status] || search.status} · {search.result_count} вакансий{busy(search.status) || search.status === "failed" ? " в предыдущей выдаче" : ""}</small>
          {search.progress?.message && <small>{search.progress.message}</small>}
          {search.status === "complete" && !search.result_count && <small>{exclusionSummary(search.progress)}</small>}
          {search.completed_at && <small>{search.status === "failed" ? "Запуск завершился ошибкой" : "Обновлён"} {new Date(search.completed_at).toLocaleString("ru-RU")}</small>}
          {search.next_run_at && <small>Следующий автозапуск: {new Date(search.next_run_at).toLocaleString("ru-RU", {timeZone: search.schedule_timezone || "Europe/Moscow"})} (Москва)</small>}</div>
        <div className="button-row"><button className="button" disabled={s.pending || busy(search.status)} onClick={() => {
          s.setSelected(search.id); s.setEditing(false);
          void s.action(() => api(`searches/${search.id}/run`, "POST"), "Поиск поставлен в очередь");
        }}>{busy(search.status) ? statusLabel[search.status] : "Запустить"}</button>
          <button className="button" disabled={s.pending || busy(search.status)} onClick={() => {s.setSelected(search.id); s.setEditing(true);}}>Настроить</button>
          <button className="text-button danger" disabled={s.pending || busy(search.status)} onClick={() => void s.action(async () => {
            await api(`searches/${search.id}`, "DELETE"); if(s.selected === search.id) s.setSelected(null);
          }, "Поиск убран из списка. История сохранена.")}>Удалить</button></div>
      </div>)}
      {s.searches.isSuccess && !s.searches.data.length && <div className="empty-state"><h3>Начните с резюме</h3>
        <p>После загрузки автоматически появится поиск с навыками из вашего файла.</p><button className="button" onClick={() => s.navigate("resumes")}>Загрузить резюме</button></div>}
    </section>
    <SearchPolicySettings/>
    {s.editing && <SearchEditor key={s.current?.id || "new"} selected={s.current} resumes={s.resumes.data || []} pending={s.pending}
      onCancel={() => s.setEditing(false)} onSave={async body => {await s.action(async () => {
        const saved = await api<SavedSearch>(s.current ? `searches/${s.current.id}` : "searches", s.current ? "PUT" : "POST", body);
        s.setSelected(saved.id); s.setEditing(false);
      }, "Настройки сохранены. Запустите поиск для обновления результатов.");}}/>}
    {s.combined && Boolean(s.searches.data?.length) && <CombinedResults searches={s.searches.data || []} resumes={s.resumes.data || []}/>}
    {!s.editing && s.current && <section className="panel padded"><SearchProgress progress={s.current.progress} status={s.current.status} errors={s.current.errors}/></section>}
    {!s.editing && !busy(s.current?.status || "") && s.detail.isPending && s.current && <p role="status">Загружаем результаты…</p>}
    {s.detail.error && <p className="notice error" role="alert">{s.detail.error.message}</p>}
    {!s.editing && !busy(s.current?.status || "") && s.detail.data && <SearchResults key={`${s.detail.data.id}/${s.detail.data.completed_at}`} search={s.detail.data}
      filename={s.resumes.data?.find(r => r.id === s.current?.resume_id)?.filename || "Резюме"}/>}
  </>;
}
