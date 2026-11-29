"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { Copy, FileText } from "lucide-react";
import { AssistantCapture } from "./assistant-capture";
import { ApplicationAnswerCards, type ApplicationAnswer } from "./application-answer-cards";

type Resume = {id: string; filename: string; variant: string; reason?: string};
type Style = "brief" | "professional" | "warm";
type Draft = {id: string; question: string; instruction: string; vacancy: string; language: string; resume_id: string | null;
  mode?: "reply" | "application"; vacancy_id?: string; vacancy_url?: string; summary?: boolean;
  status: "queued" | "working" | "ready" | "failed"; created_at: string;
  result: {resume?: Resume; variants?: Partial<Record<Style, string>>; facts?: Record<string, string>; evidence_ids?: string[]; note?: string; error?: string;
    answers?: ApplicationAnswer[]; vacancy?: {title: string; company: string; location: string; canonical_url: string; description: string};
    source?: {status: string; source_url: string; note: string}; progress?: {done: number; total: number}}};
type VacancySource = {id?: string; vacancy_id?: string; vacancy_url?: string; resume_id?: string; title?: string; company?: string; location?: string};
const applicationQuestion = "Prepare application answers and a short tailored opening message.";
type Overview = {drafts: Draft[]; resumes: Resume[]; media_enabled: boolean; notify_enabled: boolean};
const statusLabel = {queued:"В очереди", working:"Готовим ответ", ready:"Готово", failed:"Требует внимания"};

export function ReplyAssistant({telegram = false}: {telegram?: boolean}) {
  const base = telegram ? "/api/telegram-assistant" : "/api/backend/assistant";
  const [data, setData] = useState<Overview | null>(null);
  const [question, setQuestion] = useState("");
  const [vacancy, setVacancy] = useState("");
  const [mode, setMode] = useState<"reply" | "application">("reply");
  const [source, setSource] = useState<VacancySource | null>(null);
  const [autoSource, setAutoSource] = useState<VacancySource | null>(null);
  const initialized = useRef(false);
  const autoStarted = useRef("");
  const historyToLoad = useRef("");
  const [instruction, setInstruction] = useState("");
  const [language, setLanguage] = useState("en");
  const [resume, setResume] = useState("");
  const [notify, setNotify] = useState(false);
  const [active, setActive] = useState("");
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState("");
  const [revision, setRevision] = useState(0);
  const [edited, setEdited] = useState<{key:string; text:string} | null>(null);
  const retry = useRef({signature:"", id:""});
  const form = useRef<HTMLTextAreaElement>(null);
  const selected = active ? data?.drafts.find(d => d.id === active) : autoSource ? undefined : data?.drafts[0];
  const pending = data?.drafts.some(d => d.status === "working" || d.status === "queued");
  const key = selected?.id || "";
  const variants = selected?.result.variants;
  const answer = edited?.key === key ? edited.text : variants?.professional || variants?.brief || variants?.warm || "";

  const request = useCallback(async (path: string, options: RequestInit = {}) => {
    const headers = new Headers(options.headers);
    if (telegram) {
      const init = window.Telegram?.WebApp?.initData;
      if (!init) throw new Error("Откройте помощника кнопкой в личном чате с ботом.");
      headers.set("X-Telegram-Init-Data", init);
    }
    const response = await fetch(base + path, {...options, headers, cache:"no-store"});
    if (!response.ok) {
      const info = await response.json().catch(() => ({}));
      throw new Error(response.status === 401 ? "Войдите снова или откройте мини-приложение из своего бота."
        : typeof info.detail === "string" ? info.detail : "Запрос не выполнен. Проверьте соединение и попробуйте ещё раз.");
    }
    return response.json();
  }, [base, telegram]);

  useEffect(() => {
    if (initialized.current) return;
    initialized.current = true;
    window.Telegram?.WebApp?.ready(); window.Telegram?.WebApp?.expand();
    try {
      const context = sessionStorage.getItem("jobpilot-vacancy");
      let entry: VacancySource | null = null;
      if (context?.startsWith("{")) {
        const decoded = JSON.parse(context);
        if (decoded.version === 2 && (decoded.vacancy_id || decoded.vacancy_url)) entry = decoded;
      } else if (context) {
        setVacancy(context.slice(0, 3000)); sessionStorage.removeItem("jobpilot-vacancy");
        setQuestion("Подготовь первое сообщение рекрутеру по этой вакансии.");
      }
      const params = new URLSearchParams(window.location.search);
      if (!entry && (params.get("vacancy") || params.get("job"))) {
        entry = {id: crypto.randomUUID(), vacancy_id: params.get("vacancy") || undefined, vacancy_url: params.get("job") || undefined};
        sessionStorage.setItem("jobpilot-vacancy", JSON.stringify({version: 2, ...entry}));
      }
      if (entry) {
        setSource(entry); setAutoSource(entry); setMode("application"); setResume(entry.resume_id || "");
        setVacancy([entry.title, entry.company, entry.location].filter(Boolean).join("\n"));
      }
    } catch { /* The form also accepts context manually. */ }
    if (!telegram) {
      if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
      try {
        const value = sessionStorage.getItem("jobpilot-share");
        if (value) { setQuestion(value.slice(0, 4000)); sessionStorage.removeItem("jobpilot-share"); }
      } catch { /* Clipboard and typing remain available. */ }
    }
  }, [telegram]);

  useEffect(() => {
    if (!data || !autoSource || autoStarted.current === autoSource.id) return;
    autoStarted.current = autoSource.id || "started";
    setBusy(true); setError("");
    const body = {question: applicationQuestion, instruction: "", vacancy: "", language: "en", resume_id: autoSource.resume_id || null,
      notify: false, mode: "application", vacancy_id: autoSource.vacancy_id || null, vacancy_url: autoSource.vacancy_url || ""};
    const id = autoSource.id || crypto.randomUUID();
    retry.current = {signature: JSON.stringify(body), id};
    request("", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({...body, id})})
      .then(result => {setActive(result.id); setRevision(n => n + 1); setAutoSource(null);
        setFeedback("Вакансия и вопросы переданы на подготовку. Ответы будут появляться отдельными карточками.");
        try {sessionStorage.removeItem("jobpilot-vacancy"); const url = new URL(window.location.href); url.searchParams.delete("vacancy"); url.searchParams.delete("job"); window.history.replaceState(null, "", url); } catch { /* Request remains durable on the server. */ }
      }).catch(e => setError(e instanceof Error ? e.message : "Не удалось начать подготовку"))
      .finally(() => setBusy(false));
  }, [data, autoSource, request]);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const detail = /^[a-f0-9-]{36}$/.test(active) ? `&active=${encodeURIComponent(active)}` : "";
        const next = await request("?compact=true" + detail, {signal:controller.signal});
        if (!controller.signal.aborted) setData(next);
      } catch (e) {
        if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "История недоступна.");
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, pending ? 2200 : 12000);
      }
    }
    void refresh();
    return () => {controller.abort(); clearTimeout(timer);};
  }, [request, pending, revision, active]);

  useEffect(() => {
    if (selected && !selected.summary && historyToLoad.current === selected.id) {
      historyToLoad.current = ""; loadDraft(selected);
    }
  }, [selected]);

  async function act(fn: () => Promise<void>) {
    setBusy(true); setError(""); setFeedback("");
    try {await fn();}
    catch (e) {setError(e instanceof Error ? e.message : "Не удалось выполнить действие.");}
    finally {setBusy(false);}
  }

  async function submit() {
    const body = {question:question.trim() || (mode === "application" ? applicationQuestion : ""), instruction:instruction.trim(), vacancy:mode === "application" ? "" : vacancy.trim(),
      language, resume_id:resume || null, notify, mode, vacancy_id: mode === "application" ? source?.vacancy_id || null : null,
      vacancy_url: mode === "application" ? source?.vacancy_url || "" : ""};
    const signature = JSON.stringify(body);
    if (retry.current.signature !== signature) retry.current = {signature, id:crypto.randomUUID()};
    const result = await request("", {method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({...body, id:retry.current.id})});
    retry.current.signature = "";
    setActive(result.id); setEdited(null); setRevision(n => n+1);
    setFeedback("Запрос принят. Ответ появится в истории, даже если закрыть страницу.");
  }

  async function regenerate(draft: Draft) {
    const body = {id: crypto.randomUUID(), mode: "application", question: draft.question || applicationQuestion,
      instruction: draft.instruction || "", language: "en", vacancy: "", resume_id: draft.resume_id || null,
      vacancy_id: draft.vacancy_id || null, vacancy_url: draft.vacancy_url || "", notify: false};
    const result = await request("", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    setActive(result.id); setRevision(n => n + 1);
    setFeedback("Ответы готовятся заново по актуальному резюме и вакансии. Предыдущая подготовка сохранена в истории.");
  }

  function loadDraft(draft: Draft) {
    setMode(draft.mode || "reply"); setSource({vacancy_id: draft.vacancy_id, vacancy_url: draft.vacancy_url,
      title: draft.result.vacancy?.title, company: draft.result.vacancy?.company, location: draft.result.vacancy?.location});
    setQuestion(draft.question === applicationQuestion ? "" : draft.question); setInstruction(draft.instruction);
    setVacancy(draft.vacancy || ""); setLanguage(draft.language); setResume(draft.resume_id || "");
  }
  const applicationView = mode === "application" || selected?.mode === "application";
  const requestForm = <form className="panel padded" onSubmit={e => {e.preventDefault(); void act(submit);}}>
      <label>{mode === "application" ? "Дополнительные вопросы анкеты — каждый с новой строки" : "Сообщение рекрутера или описание вакансии"}
        <textarea ref={form} rows={5} value={question} maxLength={4000} required={mode !== "application"}
          placeholder="Вставьте вопрос или перешлите его личному боту" onChange={e => setQuestion(e.target.value)}/>
      </label>
      {data?.media_enabled && <AssistantCapture disabled={busy} onError={setError}
        recognize={async (kind, blob) => (await request("/media/" + kind, {method:"POST",body:blob})).text}
        onText={(value, target) => {
          const update = (old:string) => [old.trim(),value].filter(Boolean).join("\n").slice(0,target === "question" ? 4000 : 800);
          (target === "question" ? setQuestion : setInstruction)(update);
        }}/>}
      <label>Пожелание к ответу
        <textarea rows={2} value={instruction} maxLength={800} onChange={e => setInstruction(e.target.value)}
          placeholder="Например, предложи созвон завтра и спроси про стек"/>
      </label>
      {mode !== "application" && <details open={vacancy ? true : undefined}><summary>Контекст вакансии</summary>
        <label>Название и описание<textarea rows={3} maxLength={3000} value={vacancy} onChange={e => setVacancy(e.target.value)}/></label>
      </details>}
      <div className="form-grid two">
        <label>Резюме<select value={resume} onChange={e => setResume(e.target.value)}>
          <option value="">Подобрать по сообщению</option>
          {data?.resumes.map(r => <option key={r.id} value={r.id}>{r.filename}</option>)}</select></label>
        <label>Язык ответа<select value={language} onChange={e => setLanguage(e.target.value)}>
          <option value="en">English</option>
        </select></label>
      </div>
      {data?.notify_enabled && <label className="check-label"><input type="checkbox" checked={notify}
        onChange={e => setNotify(e.target.checked)}/>Прислать готовый ответ мне в Telegram</label>}
      <button className="button primary" disabled={busy || !data || selected?.summary || (mode === "reply" && !question.trim())}>{mode === "application" ? "Подготовить ответы на вопросы" : "Подготовить ответ"}</button>
    </form>;
  return <div className="reply-assistant">
    {!telegram && !applicationView && <p><a href="/android">Установить помощник для Android</a></p>}
    {applicationView && <section className="panel padded"><h2>{source?.title || selected?.result.vacancy?.title || "Ответы по вакансии"}</h2><p>{source?.company || selected?.result.vacancy?.company} · {source?.location || selected?.result.vacancy?.location}</p>
      <p>Ответы по сохранённому описанию и доступным вопросам анкеты — на английском, по одному выбранному резюме.</p>
      <button type="button" className="text-button" onClick={() => {setMode("reply"); setSource(null); setAutoSource(null); setQuestion(""); setActive("new");}}>Обычное сообщение</button></section>}
    {applicationView ? <details className="panel padded" onToggle={event => {
      if (event.currentTarget.open && selected?.mode === "application" && mode !== "application") loadDraft(selected);
    }}><summary>Добавить вопросы или изменить подготовку</summary>{requestForm}</details> : requestForm}
    {error && <p role="alert" className="notice error">{error}</p>}
    {feedback && <p role="status" className="notice">{feedback}</p>}
    {selected?.summary && <p role="status">Загружаем выбранную подготовку…</p>}
    {selected && !selected.summary && <section className="panel padded">
      <h2>{selected.status === "ready" ? selected.mode === "application" ? "Ответы по вакансии" : "Готовый ответ" : statusLabel[selected.status]}</h2>
      <p className="original-question">{selected.mode === "application" ? selected.result.vacancy?.title || "Подготовка ответов по вакансии" : selected.question}</p>
      {selected.result.source && <p className="notice">{selected.result.source.note}</p>}
      {selected.result.progress && <p role="status">Обработано {selected.result.progress.done} из {selected.result.progress.total} карточек</p>}
      {selected.result.vacancy && <details><summary>Описание вакансии, использованное для ответов</summary><p className="description">{selected.result.vacancy.description}</p>
        <a href={selected.result.vacancy.canonical_url} target="_blank" rel="noreferrer">Первоисточник ↗</a></details>}
      {selected.result.error && <p role="alert">{selected.result.error}</p>}
      {selected.mode === "application" && (selected.status === "ready" || selected.status === "failed") &&
        <button type="button" className="button" disabled={busy} onClick={() => void act(() => regenerate(selected))}>Обновить ответы</button>}
      {selected.result.answers && <ApplicationAnswerCards draftId={selected.id} answers={selected.result.answers} facts={selected.result.facts || {}} busy={busy}
        onCopy={value => void act(async () => {if (!navigator.clipboard) throw new Error("Выделите текст и скопируйте через меню телефона.");
          await navigator.clipboard.writeText(value); setFeedback("Ответ скопирован.");})}/>}
      {variants && <>
        {selected.result.note && <p>{selected.result.note}</p>}
        {!selected.result.answers && <><label>Текст для отправки<textarea rows={5} value={answer}
          onChange={e => setEdited({key,text:e.target.value})}/></label>
        <div className="button-row">
          <button className="button primary" disabled={busy || !answer.trim()} onClick={() => void act(async () => {
            if (!navigator.clipboard) throw new Error("Выделите текст ответа и скопируйте через меню телефона.");
            await navigator.clipboard.writeText(answer); setFeedback("Ответ скопирован.");
          })}><Copy size={15}/> Скопировать</button></div></>}
        <div className="button-row">
          {selected.result.resume && (telegram
            ? <button className="button" disabled={busy} onClick={() => void act(async () => {
                await request("/"+selected.id+"/document", {method:"POST"}); setFeedback("Резюме отправлено вам в личный чат с ботом.");
              })}><FileText size={16}/> Получить резюме в боте</button>
            : <a className="button" download={selected.result.resume.filename} href={base+"/"+selected.id+"/file"}>
              <FileText size={16}/> Скачать резюме</a>)}
        </div>
        <small>{selected.result.resume?.filename} · {selected.result.resume?.reason}</small>
        {Object.keys(selected.result.facts || {}).length > 0 && <details><summary>Факты, переданные модели</summary>
          <ul>{Object.entries(selected.result.facts!).map(([id,fact]) => <li key={id}>{fact}</li>)}</ul></details>}
      </>}
      <button className="text-button" onClick={() => {
        loadDraft(selected);
        form.current?.closest("details")?.setAttribute("open", ""); form.current?.focus();
      }}>Уточнить запрос</button>
    </section>}
    <section className="panel padded"><h2>История за 7 дней</h2>
      {!data ? <p>Загружаем историю…</p> : !data.drafts.length && <p>Здесь появится первый подготовленный ответ.</p>}
      {data?.drafts.map(d => <div className="draft-row" key={d.id}>
        <button className="text-button" aria-pressed={selected?.id === d.id} onClick={() => {
          setActive(d.id); if (d.summary) {historyToLoad.current = d.id; setSource(null);} else loadDraft(d); setConfirmDelete(""); setFeedback("");
        }}>{d.mode === "application" ? d.result.vacancy?.title || "Ответы по вакансии" : d.question}<small>{statusLabel[d.status]} · {new Date(d.created_at).toLocaleString("ru-RU")}</small></button>
        {confirmDelete === d.id ? <div className="button-row">
          <button className="text-button danger" disabled={busy} onClick={() => void act(async () => {
            await request("/"+d.id, {method:"DELETE"}); setConfirmDelete(""); setRevision(n => n+1);
          })}>Подтвердить удаление</button><button className="text-button" onClick={() => setConfirmDelete("")}>Отмена</button>
        </div> : <button className="text-button" onClick={() => setConfirmDelete(d.id)}>Удалить</button>}
      </div>)}
    </section>
  </div>;
}
