"use client";
import {useEffect, useRef, useState} from "react";
import {ArrowUp, FileCheck2, Github, LoaderCircle, Sparkles} from "lucide-react";
import {github, repo, type DraftFile} from "@/lib/github-development";
import {useAssistantRequest} from "./cv-client";
import {PublishDraft} from "./publish-draft";

const storage = "jobpilot.developer.task";
const endpoint = "/api/backend/assistant/develop/tasks/";
type Job = {
  state: "running" | "failed" | "cancelled" | "ready" | "clarify";
  progress?: {
    model?: string; elapsed: number; times: number[]; step: number; limit: number;
    characters: number; idle: number | null; files: string[];
  };
  issue?: string; previous?: string; instruction: string; steps: string[]; summary: string;
  result: {sha: string; tree: string; files: DraftFile[]} | null;
};

function duration(seconds: number) {
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

function TaskProgress({job}: {job: Job}) {
  const running = job.state === "running";
  const [expanded, setExpanded] = useState(false);
  const {steps, progress} = job;
  const last = steps.length - 1;
  const end = running ? Math.max(last, 0) : steps.length;
  const start = running || job.state === "failed" ? Math.max(0, end - 2) : end;
  const stepTime = progress && progress.elapsed - (progress.times[last] ?? 0);
  const generating = running && progress && progress.idle !== null;
  return <section className="agent-progress" aria-label="Ход работы">
    <div className="agent-heading">
      <strong>Ход работы</strong>
      {!!progress?.step && <span>Шаг {progress.step} из {progress.limit}</span>}
      {progress && <span className="agent-clock" aria-label="Прошло времени">{duration(progress.elapsed)}</span>}
    </div>
    {progress?.model && <small>{progress.model}</small>}
    {running && <>
      <div className="agent-current" role="status">
        <LoaderCircle size={17} aria-hidden="true"/>
        <strong>{steps[last] || "Запускаю задачу…"}</strong>
      </div>
      <div className="agent-metrics" aria-live="off">
        {stepTime !== undefined && <span>На этапе {duration(stepTime)}</span>}
        {generating && <span>Получено символов · {progress.characters.toLocaleString("ru-RU")}</span>}
        {generating && progress.idle !== null && progress.idle >= 15 &&
          <span>Без новых данных {duration(progress.idle)}</span>}
      </div>
    </>}
    {!!progress?.files.length && <ul className="agent-files" aria-label="Файлы в черновике">
      {progress.files.map(path => <li key={path}><FileCheck2 size={15} aria-hidden="true"/>{path}</li>)}
    </ul>}
    {start > 0 && <button className="agent-toggle" aria-expanded={expanded} onClick={() => setExpanded(v => !v)}>
      {expanded ? "Свернуть историю" : "Вся история · " + end}
    </button>}
    {end > (expanded ? 0 : start) && <ol>
      {steps.map((step,i) => i < end && (expanded || i >= start) &&
        <li key={i}>{progress && <span>{duration(progress.times[i])}</span>}{step}</li>)}
    </ol>}
  </section>;
}

export function DevelopmentAgent() {
  const request = useAssistantRequest(false);
  const [key, setKey] = useState("");
  const [job, setJob] = useState<Job>();
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [starting, setStarting] = useState(false);
  const [retry, setRetry] = useState(0);
  const [published, setPublished] = useState("");
  const log = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const running = !!key && (!job || job.state === "running");
  const ready = job?.state === "ready" && !!job.result?.files.length;

  function remember(id: string) {
    setKey(id);
    try { sessionStorage.setItem(storage, id); } catch { /* Polling still works in this tab. */ }
  }
  useEffect(() => {
    try {
      const id = sessionStorage.getItem(storage);
      if (id && /^[a-f0-9]{32}$/.test(id)) setKey(id);
    } catch { /* Storage is optional. */ }
  }, []);
  useEffect(() => {
    if (!key) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    let failures = 0;
    async function poll() {
      try {
        const response = await fetch(endpoint + key, {cache:"no-store", signal: AbortSignal.timeout(12000)});
        if (stopped) return;
        if (response.status === 404) {
          remember(""); setJob(undefined);
          setError("Задача больше недоступна. Запустите её заново.");
          return;
        }
        if (!response.ok) throw new Error();
        const next: Job = await response.json();
        if (stopped) return;
        failures = 0;
        setError(""); setJob(next);
        if (next.state !== "running") {
          if (next.state === "failed" || next.state === "cancelled") {
            setText(next.result?.files.length ? "" : next.instruction);
          }
          return;
        }
      } catch {
        if (stopped) return;
        if (++failures >= 3) {
          setError("Нет связи с сервером. Восстанавливаю соединение…");
        }
      }
      timer = setTimeout(poll, failures ? Math.min(10000, 1000 * 2 ** Math.min(failures, 4)) : 1000);
    }
    void poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [key, retry]);
  useEffect(() => {
    if (log.current && follow.current) log.current.scrollTop = log.current.scrollHeight;
  }, [job?.steps.length, job?.state, job?.progress?.files.length]);

  async function start(instruction = text.trim()) {
    if (starting || running || !instruction) return;
    setStarting(true); setError("");
    try {
      const response = await request("/develop/tasks", {instruction, previous: job?.result ? key : job?.previous},
        AbortSignal.timeout(15000));
      const {id} = await response.json();
      follow.current = true;
      setJob({state:"running", instruction, steps:[], summary:"", result:null});
      setText(""); remember(id);
    } catch (e) { setError(e instanceof Error ? e.message : "Не удалось начать задачу."); }
    finally { setStarting(false); }
  }
  async function stop() {
    try {
      const res = await fetch(endpoint + key, {method:"DELETE", signal: AbortSignal.timeout(10000)});
      if (!res.ok) throw new Error();
      setRetry(n => n+1);
    } catch { setError("Не удалось подтвердить отмену. Проверьте состояние задачи."); }
  }
  return <>
    <div className="hui-links">
      <a href={github} target="_blank" rel="noreferrer"><Github size={16}/>{repo}</a>
      <a href={github+"/actions"} target="_blank" rel="noreferrer">Проверки GitHub</a>
      <a href="/chat?mode=develop&manual=1">Ручной режим</a>
    </div>
    <div className="hui-scroll" ref={log} onScroll={({currentTarget: el}) => {
      follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
    }}>
      <div className="hui-flow">
        {!key && <div className="hui-welcome">
          <Sparkles size={32}/><h1>Что изменить в JobPilot?</h1>
          <p>Агент найдёт файлы, внесёт правки и проверит черновик. Публикация — после вашего подтверждения.</p>
        </div>}
        {running && !job && <div role="status">Восстанавливаю ход работы…</div>}
        {starting && <div role="status">Отправляю задачу…</div>}
        {job && <>
          <div className="hui-question">{job.instruction}</div>
          <TaskProgress key={key} job={job}/>
          {!running &&
            <div className="hui-answer" role="status"><Sparkles size={18}/><div>
              <strong>{ready ? "Черновик готов" : job.state === "clarify" ? "Нужно уточнение" :
                job.state === "cancelled" ? "Задача отменена" : "Задача не завершена"}</strong>
              <p>{job.summary}</p>
            </div></div>}
          {!running && job.issue && job.summary !== job.issue && <p>{job.issue}</p>}
          {!ready && !!job.result?.files.length && <div>
            <p>Проверенные правки сохранены в черновике.</p>
            {job.state !== "clarify" && <button className="hui-dark" disabled={starting || !!text.trim()}
              onClick={() => void start(job.instruction)}>Продолжить с черновика</button>}
          </div>}
          {ready && job.result && <>
            <p>Изменено файлов: {job.result.files.length}. Проверены правки и синтаксис Python и TypeScript в изменённых файлах. Сборку и тесты запустит GitHub после создания ветки.</p>
            <PublishDraft key={key} base={job.result} files={job.result.files} onPublished={setPublished}/>
          </>}
        </>}
      </div>
    </div>
    <div className="hui-bottom">
      {error && <div role="alert">{error} {running && <button onClick={() => setRetry(n => n+1)}>Проверить статус</button>}</div>}
      {running ? <button onClick={stop}>Остановить задачу</button> : <>
        {job?.previous && !published && <button disabled={starting} onClick={() => {
          remember(job.previous!); setJob(undefined); setText(""); setError("");
        }}>Предыдущая версия</button>}
        {key && <button disabled={starting} onClick={() => {
          remember(""); setJob(undefined); setText(""); setError(""); setPublished("");
        }}>Новая задача</button>}
        {!published && <div className="hui-compose">
          <textarea aria-label="Задача по коду" rows={1} maxLength={2000} disabled={starting}
            placeholder={job?.result ? "Уточните или дополните задачу" : "Опишите желаемый результат"}
            value={text} onChange={e => setText(e.target.value)}
            onKeyDown={e => {if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault(); void start();
            }}}/>
          <button className="hui-dark" aria-label="Отправить задачу" disabled={starting || !text.trim()} onClick={() => void start()}><ArrowUp size={22}/></button>
        </div>}
      </>}
      <small>Хранятся до 10 задач в течение часа или до перезапуска сервера. Не вставляйте токены в чат.</small>
    </div>
  </>;
}
