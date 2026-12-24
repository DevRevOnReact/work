"use client";
import {useOwner} from "./account";
import {useEffect, useRef, useState} from "react";
import {ArrowLeft, ArrowUp, Check, Download, FileText, Menu, MessageCircle, Sparkles, Undo2, X} from "lucide-react";
import type {Report, Source} from "./vacancy-cv";
import {downloadCV, useCVRequest} from "./cv-client";
import {DevelopmentAgent} from "./development-agent";
import {DeveloperChat} from "./developer-chat";
import {WorkspaceChat} from "./workspace-chat";
import "./cv-chat.css";
import {AdviceCards, type ReviewEdit, type Suggestion} from "./cv-advice";
import {CVBlockEditor, GenerationTime, type BlockEdit, type Proposal} from "./cv-block-editor";

type Thread = {
  id: string; source: Source; report: Report; expires: number;
  turns: {question: string; answer: string; applied?: boolean; suggestions?: Suggestion[]}[];
  versions: {report: Report; count: number}[]; pending?: Proposal;
};
const storageKey = (mini: boolean) => mini ? "telegram.cvChats" : "workspace.cvChats";
function read(mini: boolean): Thread[] {
  const saved: Thread[] = JSON.parse(sessionStorage.getItem(storageKey(mini)) || "[]");
  return saved.filter(item => item.expires > Date.now());
}
function save(mini: boolean, threads: Thread[]) {
  sessionStorage.setItem(storageKey(mini), JSON.stringify(threads));
}
function compact(report: Report): Report {
  return {...report, chat: report.chat && {message: report.chat.message}, selection: undefined, quality: undefined, matched: [], included: [],
    pipeline: report.pipeline && {id: report.pipeline.id, matrix: [], retrieved: 0}};
}
export function openChat(source: Source, report: Report, mini: boolean) {
  const id = report.pipeline!.id!;
  const threads = read(mini);
  const current = threads.find(t => t.id === id) || {id, source, report: compact(report),
    expires: Date.now() + 86400000, turns: [], versions: []};
  save(mini, [current, ...threads.filter(t => t.id !== id)].slice(0, 8));
  window.location.assign(mini ? "/telegram?view=chat&mode=cv" : "/chat?mode=cv");
}

export function ChatPage({telegram = false}: {telegram?: boolean}) {
  const owner = useOwner();
  const [threads, setThreads] = useState<Thread[]>([]);
  const [manual, setManual] = useState(false);
  const [develop, setDevelop] = useState(false);
  const [editing, setEditing] = useState(false);
  const [ready, setReady] = useState(false);
  const [menu, setMenu] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const home = telegram ? "/telegram" : "/top";
  useEffect(() => {
    try { setThreads(read(telegram)); }
    catch { setNotice("Не удалось загрузить историю вкладки."); }
    setManual(new URLSearchParams(window.location.search).get("manual") === "1");
    setDevelop(owner && !telegram && new URLSearchParams(window.location.search).get("mode") === "develop");
    setEditing(new URLSearchParams(window.location.search).get("mode") === "cv");
    setReady(true);
  }, [telegram, owner]);
  function store(next: Thread[]) {
    setThreads(next);
    try { save(telegram, next); }
    catch { setNotice("Не удалось сохранить историю. Скачайте PDF до закрытия страницы."); }
  }
  const active = editing ? threads[0] : undefined;
  function switchMode(cv: boolean) {
    const url = new URL(window.location.href);
    url.searchParams.delete("manual");
    if (cv) url.searchParams.set("mode", "cv"); else url.searchParams.delete("mode");
    if (develop) {window.location.assign(url); return;}
    window.history.replaceState(null, "", url);
    setEditing(cv); setMenu(false);
  }
  return <div className="hui" data-menu={menu}>
    {menu && <button className="hui-shade" aria-label="Закрыть меню" onClick={() => setMenu(false)}/>}
    <aside>
      <a href={home}><ArrowLeft size={18}/>JobPilot</a>
      <button disabled={busy} aria-current={!active && !develop} onClick={() => switchMode(false)}><Sparkles size={18}/>Общий чат</button>
      {owner && !telegram && <a href="/chat?mode=develop" aria-current={develop}>Разработка · GitHub</a>}
      {threads.length > 0 && <small>Резюме в этой вкладке</small>}
      {threads.map(t => <button key={t.id} disabled={busy} aria-current={active === t} onClick={() => {
        store([t, ...threads.filter(other => other !== t)]); switchMode(true);
      }}><MessageCircle size={16}/><span>{t.report.vacancy.title}<small>{t.report.vacancy.company}</small></span></button>)}
      {threads.length > 0 && <small className="hui-info">Скачайте резюме в течение 24 часов.</small>}
    </aside>
    <div className="hui-body">
      <div className="hui-top">
        <button className="hui-menu" aria-label="Чаты" onClick={() => setMenu(true)}><Menu size={22}/></button>
        <strong>Huihui</strong><span>{develop ? "Разработка" : active ? "Редактор CV" : "Помощник JobPilot"}</span>
        {(active || develop) && <button disabled={busy} onClick={() => switchMode(false)}>Общий чат</button>}
        <a href={home} aria-label="Вернуться к вакансиям"><X size={21}/></a>
      </div>
      {notice && <div role="alert">{notice}</div>}
      {develop ? (manual ? <DeveloperChat/> : <DevelopmentAgent/>) : active ? <Conversation key={active.id} thread={active} telegram={telegram} busy={busy} setBusy={setBusy}
        update={item => store([item, ...threads.slice(1)])}/> : ready &&
        <WorkspaceChat telegram={telegram} busy={busy} setBusy={setBusy}/>}
    </div>
  </div>;
}

function Conversation({thread, telegram, busy, setBusy, update}: {
  thread: Thread; telegram: boolean; busy: boolean; setBusy: (v: boolean) => void; update: (t: Thread) => void;
}) {
  const {source, report, turns, pending, versions} = thread;
  const request = useCVRequest(telegram);
  const [text, setText] = useState("");
  const [sending, setSending] = useState("");
  const [jump, setJump] = useState<Suggestion>();
  const advice = turns.at(-1)?.suggestions;
  function openEditor(item?: Suggestion) {
    setStatus("");
    setJump(item && {...item});
    setEditorOpen(true);
    preview.current?.showModal();
  }
  const [status, setStatus] = useState("");
  const log = useRef<HTMLDivElement>(null);
  const latestAnswer = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const preview = useRef<HTMLDialogElement>(null);
  const [editorOpen, setEditorOpen] = useState(false);
  useEffect(() => {
    if ((pending || advice?.length) && latestAnswer.current) latestAnswer.current.scrollIntoView({block: "start"});
    else if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [turns, sending, pending, advice]);

  function apply() {
    if (!pending || busy) return;
    update({...thread, report: compact(pending), pending: undefined,
      turns: turns.map((t, i) => i === turns.length-1 ? {...t, applied: true} : t),
      versions: [...versions, {report, count: turns.length-1}].slice(-10)});
    setStatus("");
  }
  function reject() {
    if (!pending || busy) return;
    if (!pending.chat.changes.some(c => c.index !== undefined)) setText(turns[turns.length-1].question);
    update({...thread, turns: turns.slice(0,-1), pending: undefined});
    setStatus("");
  }
  function undo() {
    if (!versions.length || busy || pending) return;
    const prev = versions[versions.length-1];
    update({...thread, report: prev.report, turns: turns.slice(0,prev.count), versions: versions.slice(0,-1)});
    setStatus("");
  }
  async function send(instruction: string, edit?: BlockEdit, review?: {indices?: number[]; edits?: ReviewEdit[]}) {
    if (!instruction || busy || pending) return;
    setBusy(true); setSending(edit ? "" : instruction); setStatus("");
    try {
      const response = await request("/chat", {...source, resume_id: report.resume.id, huihui_only: true,
        case_snapshot: report.snapshot || report.pipeline?.id, document_sha256: report.document_sha256, instruction, block_edit: edit,
        review_indices: review?.indices, review_edits: review?.edits});
      const next: Proposal = await response.json();
      setJump(undefined);
      if (review?.indices && next.chat.suggestions?.length && preview.current?.open) {
        setJump({...next.chat.suggestions[0]});
      }
      const change = next.chat.changes.length > 0;
      const manual = !!review?.edits || edit?.action === "move" || edit?.action === "delete" || edit?.action === "edit" || !!edit?.manual;
      const target = edit && report.blocks?.[edit.indices[0]];
      const label = edit?.action === "append" ? target?.text : target?.group !== undefined ? report.blocks?.[target.group].text : "";
      const question = edit ? label + " · " + (manual && edit.action !== "delete" && edit.action !== "move" ? "Ручная правка" : instruction) : instruction;
      // Only carry forward untouched anchors. Pending changes reveal these cards on approval.
      let suggestions = next.chat.suggestions;
      if ((review?.edits || edit && ["edit", "rewrite", "before", "after"].includes(edit.action)) && advice && report.blocks && next.blocks) {
        const replacements = next.chat.changes.filter(c => c.before).map(c => c.index);
        const insertions = next.chat.changes.flatMap(c => !c.before && c.index !== undefined ? [c.index] : []).sort((a,b) => a-b);
        suggestions = advice.flatMap(item => {
          const index = insertions.reduce((offset, at) => offset >= at ? offset + 1 : offset, item.index);
          if (replacements.includes(index) || edit?.indices.includes(item.index) ||
              review?.edits?.some(c => c.index === item.index)) return [];
          const before = report.blocks?.[item.index], after = next.blocks?.[index];
          return before && after?.generate && before.text === after.text ? [{...item, index}] : [];
        });
      }
      update({...thread, turns: [...turns, {question, answer: next.chat.message, applied: manual, suggestions}],
        pending: change && !manual ? {...compact(next), chat: next.chat} : undefined,
        versions: manual ? [...versions, {report, count: turns.length}].slice(-10) : versions,
        report: change && !manual ? report : compact(next)});
      if (!edit && !review) setText("");
    } catch (e) { setStatus(e instanceof Error ? e.message : "Ошибка запроса"); }
    finally { setBusy(false); setSending(""); }
  }
  async function restoreBlocks() {
    if (busy || pending || report.blocks) return;
    setBusy(true); setStatus("");
    try {
      const response = await request("/blocks", {...source, resume_id: report.resume.id, huihui_only: true,
        case_snapshot: report.snapshot || report.pipeline?.id, document_sha256: report.document_sha256});
      const {blocks} = await response.json();
      update({...thread, report: {...report, blocks}});
    } catch (e) { setStatus(e instanceof Error ? e.message : "Не удалось открыть редактор"); }
    finally { setBusy(false); }
  }
  async function download() {
    setBusy(true); setStatus("");
    try { setStatus(await downloadCV(request, telegram, source, report)); }
    catch (e) { setStatus(e instanceof Error ? e.message : "Не удалось скачать PDF"); }
    finally { setBusy(false); }
  }
  return <>
    <div className="hui-doc">
      <button onClick={() => openEditor()}><FileText size={20}/>
        <span>{report.blocks?.find(b => b.kind === "role")?.text || report.vacancy.title} · {report.vacancy.company}<small>{report.blocks ? "Открыть редактор CV" : "Просмотреть текст CV"}</small></span></button>
      <button disabled={busy || !!pending} onClick={download} aria-label={telegram ? "Получить CV в боте" : "Скачать CV (PDF)"}>
        <Download size={17}/>{telegram ? "В бот" : "PDF"}</button>
    </div>
    <CVBlockEditor dialog={preview} report={report} pending={pending} busy={busy} telegram={telegram}
      advice={advice} jump={jump} review={(indices, instruction) => send(
        ["Как улучшить выделенные пункты?", instruction].filter(Boolean).join(" "), undefined, {indices})}
      send={send} apply={apply} reject={reject} undo={versions.length ? undo : undefined} download={download}
      restoreBlocks={restoreBlocks} onClose={() => {setJump(undefined); setEditorOpen(false);}}
      status={editorOpen ? status : ""} clearStatus={() => setStatus("")}/>
    <div className="hui-scroll" role="log" ref={log}>
      <div className="hui-flow">
        {!turns.length && !sending && <div className="hui-welcome">
          <Sparkles size={32}/><h1>Что улучшим в резюме?</h1>
          {["Исправь ошибки в английском", "Сократи Summary до двух предложений", "Как усилить описание опыта?"].map(q =>
            <button key={q} disabled={busy} onClick={() => {if (q.startsWith("Как ")) void send(q); else {setText(q); input.current?.focus();}}}>{q}</button>)}
        </div>}
        {turns.map((turn, i) => <div key={i}>
          <div className="hui-question">{turn.question}</div>
          <div className="hui-answer" ref={i === turns.length - 1 ? latestAnswer : null}><Sparkles size={18}/><div>{turn.answer}
            {turn.applied && <small>Правки применены</small>}</div></div>
          {i === turns.length - 1 && !pending && !!advice?.length && report.blocks &&
            <AdviceCards key={report.document_sha256} items={advice} blocks={report.blocks} busy={busy}
              open={openEditor} apply={edits => void send("Применить выбранные советы", undefined, {edits})}/>}
        </div>)}
        {sending && <><div className="hui-question">{sending}</div><div role="status">
          <GenerationTime label={/^(как|что|где|разбери|оцени|дай совет|проанализируй)/i.test(sending) ? "Сверяю CV с вакансией" : "Готовлю правки"}/>
        </div></>}
        {pending?.chat.changes.map(({before, after, topic, employer}, i) => <div key={i} className="hui-diff">
          {topic && <strong>{topic}</strong>}
          {before && <><small>Было</small>{before}</>}
          <small>{employer ? "Новый пример · " + employer : !after ? "Удалить повтор" : "Предложение"}</small>{after}</div>)}
      </div>
    </div>
    <div className="hui-bottom">
      {!editorOpen && status && <div role="status">{status}</div>}
      {pending ? <div className="hui-actions">
        <button disabled={busy} className="hui-dark" onClick={apply}><Check size={16}/>Применить правки</button>
        <button disabled={busy} onClick={reject}>Отклонить</button>
      </div> : <>
        {!!versions.length && <button disabled={busy} onClick={undo}><Undo2 size={15}/>Отменить правку</button>}
        <div className="hui-compose">
          <textarea ref={input} rows={1} placeholder="Опишите правку или вставьте разбор вакансии" aria-label="Сообщение для Huihui"
            value={text} maxLength={6000} disabled={busy} onChange={e => setText(e.target.value)}
            onKeyDown={e => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {e.preventDefault(); void send(text.trim());}
            }}/>
          <button className="hui-dark" aria-label="Отправить" disabled={!text.trim() || busy} onClick={() => void send(text.trim())}><ArrowUp size={22}/></button>
        </div>
      </>}
      <small>Проверьте факты перед применением. Исходное резюме не изменится.</small>
    </div>
  </>;
}
