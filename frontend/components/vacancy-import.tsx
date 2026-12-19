"use client";
import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowUpRight, ChevronRight, Link2, Pencil, X } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { WorkspaceState } from "@/hooks/use-workspace";
import { VacancyCV } from "./vacancy-cv";

type Posting = {title: string; company: string; location: string; description: string};
type Imported = Posting & {vacancy_id: string; canonical_url: string};
type Recent = Omit<Imported, "location" | "description">;
const blank: Posting = {title: "", company: "", location: "", description: ""};

export function VacancyImport({resumes, onUpload}: Pick<WorkspaceState, "resumes"> & {onUpload: () => void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const [url, setUrl] = useState("");
  const [manual, setManual] = useState<Posting | null>(null);
  const [revision, setRevision] = useState(0);
  const [job, setJob] = useState<Imported | null>(null);
  const [resume, setResume] = useState<string | null>(null);
  const selectedResume = resume ?? resumes.data?.find(r => r.active)?.id ?? "";
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [offset, setOffset] = useState(0);
  const query = useQueryClient();
  const recent = useQuery<Recent[]>({
    queryKey: ["imported-vacancies", offset], enabled: open && !job && !manual,
    queryFn: () => api(`vacancies/imported?offset=${offset}`), retry: false, staleTime: 60000,
  });
  const showCard = job && !manual;
  async function save(link: string, posting: Posting | null = null, refresh = false) {
    if (busy) return;
    setError(""); setBusy(true);
    const normalized = /^https?:\/\//i.test(link.trim()) ? link.trim() : "https://" + link.trim();
    setUrl(normalized);
    try {
      const saved = await api<Imported>("vacancies/import", "POST", {url: normalized, posting, refresh});
      setRevision(v => v + 1);
      setUrl(saved.canonical_url); setJob(saved); setManual(null); setOffset(0);
      void query.invalidateQueries({queryKey: ["imported-vacancies"]});
      dialog.current?.scrollTo(0, 0);
    } catch (e) {
      if (!refresh && e instanceof ApiError && e.status === 424) setManual(prev => prev ?? blank);
      setError(e instanceof Error ? e.message : "Не удалось сохранить вакансию.");
    } finally {setBusy(false);}
  }
  function back() {
    setError("");
    if (manual) {setManual(null); return;}
    setJob(null); setUrl(""); setResume(null);
  }
  return <>
    <button className="button link-trigger" onClick={() => {dialog.current?.showModal(); setOpen(true);}}>
      <Link2 size={17}/>Вакансия по ссылке
    </button>
    <dialog ref={dialog} className="link-dialog" aria-labelledby="link-heading" onClose={() => setOpen(false)}>
      <div className="link-header">
        {(manual || job) && <button className="icon-action" aria-label="Назад" disabled={busy} onClick={back}><ArrowLeft size={18}/></button>}
        <h2 id="link-heading">{showCard ? "Вакансия" : manual ? "Данные вакансии" : "Добавить вакансию"}</h2>
        <button className="icon-action" aria-label="Закрыть" onClick={() => dialog.current?.close()}><X size={20}/></button>
      </div>
      <div className="link-content">
        {showCard && job ? <>
          {error && <p className="notice error" role="alert">{error}</p>}
          <div className="link-job">
            <h3><a href={job.canonical_url} target="_blank" rel="noreferrer">{job.title} <ArrowUpRight size={15}/></a></h3>
            <small>{[job.company, job.location].filter(Boolean).join(" · ")}</small>
            <details><summary>Описание вакансии</summary><p className="description">{job.description}</p></details>
            <div className="button-row">
              <a className="button" href={job.canonical_url} target="_blank" rel="noreferrer">Перейти к отклику <ArrowUpRight size={14}/></a>
              <button className="text-button" disabled={busy} onClick={() => {
                if (window.confirm("Заново прочитать страницу и заменить сохранённые данные вакансии?")) void save(job.canonical_url, null, true);
              }}>{busy ? "Читаем вакансию…" : "Обновить по ссылке"}</button>
              <button className="text-button" disabled={busy} onClick={() => setManual({title: job.title, company: job.company,
              description: job.description, location: job.location})}><Pencil size={14}/>Исправить данные</button>
            </div>
          </div>
          {resumes.isPending ? <p role="status">Загружаем резюме…</p> :
            resumes.error ? <p role="alert">Не удалось загрузить резюме.</p> :
            resumes.data?.length ? <>
              <label>Исходное резюме<select value={selectedResume} onChange={e => setResume(e.target.value)}>
                <option value="">Подобрать автоматически</option>
                {resumes.data.map(r => <option key={r.id} value={r.id}>{r.filename}{r.active ? " · основное" : ""}</option>)}
              </select></label>
              <button className="text-button" onClick={() => {dialog.current?.close(); onUpload();}}>Загрузить новое основное резюме</button>
              <small>Выбранный файл задаёт основу CV. Подходящие примеры ищем во всех ваших резюме.</small>
              <VacancyCV key={revision} source={{vacancy_id: job.vacancy_id, vacancy_url: job.canonical_url, resume_id: selectedResume || undefined}}/>
            </> : <>
              <p>Вакансия сохранена. Для создания CV загрузите резюме.</p>
              <button className="button primary" onClick={() => {dialog.current?.close(); onUpload();}}>Загрузить резюме</button>
            </>}
          <button className="text-button" disabled={busy} onClick={back}>Добавить другую вакансию</button>
        </> : <>
          <form onSubmit={e => {e.preventDefault(); void save(url, manual);}}>
            <fieldset disabled={busy}>
              <label>Ссылка на вакансию<input required type="text" inputMode="url" autoComplete="off" maxLength={2000}
                placeholder="https://…" value={url} readOnly={!!job} onChange={e => {setUrl(e.target.value); setError("");}}/></label>
              {error && <p className="notice error" role="alert">{error}</p>}
              {manual && !job && <button type="button" className="text-button" disabled={!url.trim()}
                onClick={() => void save(url)}>Повторить загрузку по ссылке</button>}
              {manual && <>
                <label>Должность<input required minLength={2} maxLength={300} value={manual.title} onChange={e => setManual({...manual, title: e.target.value})}/></label>
                <div className="form-grid two">
                  <label>Компания<input required maxLength={200} value={manual.company} onChange={e => setManual({...manual, company: e.target.value})}/></label>
                  <label>Место работы<input maxLength={400} value={manual.location} onChange={e => setManual({...manual, location: e.target.value})}/></label>
                </div>
                <label>Описание вакансии<textarea required rows={7} minLength={40} maxLength={40000}
                  placeholder="Вставьте задачи и требования, минимум 40 символов" value={manual.description}
                  onChange={e => setManual({...manual, description: e.target.value})}/></label>
              </>}
              <div className="button-row">
                <button className="button primary" disabled={!url.trim()}>{busy ? manual ? "Сохраняем…" : "Читаем вакансию…" : manual ? "Сохранить" : "Добавить"}</button>
                {!manual && <button type="button" className="text-button" onClick={() => {setManual(blank); setError("");}}>Ввести вручную</button>}
              </div>
            </fieldset>
          </form>
          {!manual && (recent.data?.length || offset > 0 ? <section className="recent-links">
            <h3>Добавленные вакансии</h3>
            {recent.data?.map(row => <button key={row.vacancy_id} disabled={busy} onClick={() => void save(row.canonical_url)}>
              <span>{row.title}<small>{row.company}</small></span><ChevronRight size={16}/>
            </button>)}
            <div className="button-row">
              {offset > 0 && <button className="text-button" onClick={() => setOffset(offset - 10)}>Назад</button>}
              {recent.data?.length === 10 && <button className="text-button" onClick={() => setOffset(offset + 10)}>Далее</button>}
            </div>
          </section> : null)}
          {!manual && recent.error && <p className="notice error" role="alert">Не удалось загрузить добавленные вакансии.</p>}
        </>}
      </div>
    </dialog>
  </>;
}
