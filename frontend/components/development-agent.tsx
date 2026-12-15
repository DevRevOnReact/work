"use client";
import {useEffect, useRef, useState} from "react";
import {ArrowUp, Github, Sparkles} from "lucide-react";
import {github, repo, type DraftFile} from "@/lib/github-development";
import {useAssistantRequest} from "./cv-client";
import {PublishDraft} from "./publish-draft";

const storage = "jobpilot.developer.task";
const endpoint = "/api/backend/assistant/develop/tasks/";
type Job = {
  state: "running" | "failed" | "cancelled" | "ready" | "clarify";
  previous?: string; instruction: string; steps: string[]; summary: string;
  result: {sha: string; tree: string; files: DraftFile[]} | null;
};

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
          if (next.state === "failed" || next.state === "cancelled") setText(next.instruction);
          return;
        }
      } catch {
        if (stopped) return;
        if (++failures >= 3) {
          setError("Не удалось проверить статус. Задача может ещё выполняться.");
          return;
        }
      }
      timer = setTimeout(poll, 2000);
    }
    void poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [key, retry]);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [job?.steps.length, job?.state]);

  async function start() {
    const instruction = text.trim();
    if (starting || running || !instruction) return;
    setStarting(true); setError("");
    try {
      const response = await request("/develop/tasks", {instruction, previous: job?.result ? key : job?.previous},
        AbortSignal.timeout(15000));
      const {id} = await response.json();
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
    <div className="hui-scroll" role="log" ref={log}>
      <div className="hui-flow">
        {!key && <div className="hui-welcome">
          <Sparkles size={32}/><h1>Что изменить в JobPilot?</h1>
          <p>Huihui найдёт файлы, внесёт правки и проверит черновик. Публикация — после вашего подтверждения.</p>
        </div>}
        {job && <>
          <div className="hui-question">{job.instruction}</div>
          <details className="agent-progress">
            <summary>Ход работы · {job.steps.length}</summary>
            <ol>{job.steps.map((step,i) => <li key={i}>{step}</li>)}</ol>
          </details>
          {running ? <div role="status">{job.steps.at(-1) || "Запускаю задачу…"}</div> :
            <div className="hui-answer"><Sparkles size={18}/><div>
              <strong>{ready ? "Черновик готов" : job.state === "clarify" ? "Нужно уточнение" :
                job.state === "cancelled" ? "Задача отменена" : "Задача не завершена"}</strong>
              <p>{job.summary}</p>
            </div></div>}
          {!ready && !!job.result?.files.length &&
            <p>Промежуточные правки сохранены. Отправьте уточнение, чтобы продолжить с этого места.</p>}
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
          <button className="hui-dark" aria-label="Отправить задачу" disabled={starting || !text.trim()} onClick={start}><ArrowUp size={22}/></button>
        </div>}
      </>}
      <small>Хранятся до 10 задач в течение часа или до перезапуска сервера. Не вставляйте токены в чат.</small>
    </div>
  </>;
}
