import { Plus, Search } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { busy, statusLabel } from "@/lib/search-filters";
import type { SavedSearch } from "@/lib/types";
import type { WorkspaceState } from "@/hooks/use-workspace";
import { SearchEditor } from "./search-editor";
import { SearchResults, CombinedResults } from "./search-results";
import { SearchProgress } from "./search-progress";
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
  const current = s.current;
  const searches = s.searches.data || [];
  const active = searches.find(search => search.status === "running");
  return <>
    <section className="panel padded search-controls">
      <div className="panel-heading search-banner">
        <h2>Ваши поиски</h2>
        <div className="button-row">
          <button className="button primary" disabled={s.pending || !s.resumes.data?.length}
            onClick={() => void runAll()}><Search size={16} strokeWidth={2.5}/>Искать по всем резюме</button>
          <button className="button" onClick={() => {s.setDraftResume(""); s.setSelected(null); s.setEditing(true);}}><Plus size={16}/>Новый поиск</button>
        </div>
      </div>
      {report && <small role="status">{report}</small>}
      {s.searches.isPending && <p role="status">Загружаем поиски…</p>}
      {searches.length > 0 && <div className="search-tabs" role="group" aria-label="Выбор поиска">
        <button aria-pressed={s.combined} onClick={() => {s.setSelected("combined"); s.setEditing(false);}}>Все резюме</button>
        {searches.map(search => <button key={search.id} aria-pressed={current?.id === search.id} aria-label={search.name}
          title={search.name} onClick={() => {s.setSelected(search.id); s.setEditing(false);}}>
          <span>{search.name.replace(/ · основной поиск$/, "")}</span>
          {(busy(search.status) || search.status === "failed" || search.result_count > 0) &&
            <b className={search.status} aria-hidden>{busy(search.status) ? "…" : search.status === "failed" ? "!" : search.result_count}</b>}
        </button>)}
      </div>}
      {!s.editing && s.combined && active && <small role="status">{active.name} · {active.progress?.message || "Выполняется"}</small>}
      {current && !s.editing && <div className="current-search">
        <small>{current.enabled ? "Каждые 3 часа" : "Вручную"}
          {current.next_run_at && " · следующий запуск в " + new Date(current.next_run_at).toLocaleTimeString("ru-RU",
            {hour:"2-digit",minute:"2-digit", timeZone:current.schedule_timezone || "Europe/Moscow"}) + " МСК"}</small>
        <div className="button-row">
          <button className="button" disabled={s.pending || busy(current.status)} onClick={() =>
            void s.action(() => api(`searches/${current.id}/run`, "POST"), "Поиск поставлен в очередь")}>
            {busy(current.status) ? statusLabel[current.status] : "Запустить"}</button>
          <button className="button" disabled={s.pending || busy(current.status)} onClick={() => {s.setSelected(current.id); s.setEditing(true);}}>Настроить</button>
          <button className="text-button danger" disabled={s.pending || busy(current.status)} onClick={() => {
            if (!window.confirm(`Убрать «${current.name}» из списка поисков?`)) return;
            void s.action(async () => {await api(`searches/${current.id}`, "DELETE"); s.setSelected(null);},
              "Поиск убран из списка. История сохранена.");
          }}>Удалить</button>
        </div>
      </div>}
      {s.searches.isSuccess && !searches.length && !s.editing && <div className="empty-state">
        {s.resumes.data?.length ? <p>Запустите поиск по всем резюме или создайте свой.</p> :
          <><h3>Добавьте первое резюме</h3><p>Поиск настроится автоматически.</p>
            <button className="button" onClick={() => s.navigate("resumes")}>Загрузить резюме</button></>}
      </div>}
    </section>
    {s.editing && !s.resumes.isPending && <SearchEditor initialResume={s.draftResume} key={s.current?.id || "new-" + s.draftResume} selected={s.current} resumes={s.resumes.data || []} pending={s.pending}
      onCancel={() => s.setEditing(false)} onSave={async body => {await s.action(async () => {
        const saved = await api<SavedSearch>(s.current ? `searches/${s.current.id}` : "searches", s.current ? "PUT" : "POST", body);
        s.setSelected(saved.id); s.setEditing(false);
      }, "Настройки сохранены. Запустите поиск для обновления результатов.");}}/>}
    {s.combined && Boolean(s.searches.data?.length) && <CombinedResults searches={s.searches.data || []} resumes={s.resumes.data || []}/>}
    {!s.editing && current && current.status !== "idle" && <section className="panel padded">
      <SearchProgress progress={current.progress} status={current.status} errors={current.errors}/>
    </section>}
    {!s.editing && !busy(s.current?.status || "") && s.detail.isPending && s.current && <p role="status">Загружаем результаты…</p>}
    {s.detail.error && <p className="notice error" role="alert">{s.detail.error.message}</p>}
    {!s.editing && !busy(s.current?.status || "") && s.detail.data && <SearchResults key={`${s.detail.data.id}/${s.detail.data.completed_at}`} search={s.detail.data}
      filename={s.resumes.data?.find(r => r.id === s.current?.resume_id)?.filename || "Резюме"}/>}
    {!s.editing && <SearchPolicySettings state={s}/>}
  </>;
}
