"use client";
import {useOwner} from "./account";
import {useEffect, useRef, useState} from "react";
import {ArrowUp, Sparkles, SquarePen} from "lucide-react";
import {useAssistantRequest} from "./cv-client";
import {VacancyReplyLink} from "./vacancy-reply-link";

const sections = {
  search: ["Поиски", "/"], top: ["Топ вакансий", "/top"], companies: ["Компании", "/?view=companies"],
  resumes: ["Резюме и профиль", "/?view=resumes"], assistant: ["Помощник", "/?view=assistant"],
};
type Turn = {question: string; message: string; section: keyof typeof sections | "none";
  jobs: (React.ComponentProps<typeof VacancyReplyLink>["job"] & {score: number})[]};

export function WorkspaceChat({telegram, busy, setBusy}: {
  telegram: boolean; busy: boolean; setBusy: (v: boolean) => void;
}) {
  const owner = useOwner();
  const request = useAssistantRequest(telegram);
  const key = telegram ? "telegram.generalChat" : "workspace.generalChat";
  const [turns, setTurns] = useState<Turn[]>(() => {
    try { return JSON.parse(sessionStorage.getItem(key) || "[]"); } catch { return []; }
  });
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const log = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [turns, busy]);

  function save(next: Turn[]) {
    setTurns(next);
    try { sessionStorage.setItem(key, JSON.stringify(next)); }
    catch { setError("История доступна только до закрытия страницы."); }
  }
  async function send() {
    const question = text.trim();
    if (!question || busy) return;
    setBusy(true); setError("");
    try {
      const history = turns.slice(-3).map(t => ({question: t.question, answer: t.message}));
      const response = await request("/chat", {question, history});
      const reply: Turn = await response.json();
      save([...turns, {...reply, question}].slice(-30));
      setText("");
    } catch (e) { setError(e instanceof Error ? e.message : "Ошибка запроса"); }
    finally { setBusy(false); }
  }
  return <>
    <div className="hui-links">
      {owner && !telegram && <a href="/chat?mode=develop">Разработка · GitHub</a>}
      {Object.entries(sections).map(([id, [label, href]]) =>
        !telegram || id === "top" || id === "assistant" ?
          <a key={id} href={telegram ? (id === "top" ? "/telegram" : "/telegram?view=assistant") : href}>{label}</a> : null)}
    </div>
    <div className="hui-scroll" role="log" ref={log}>
      <div className="hui-flow">
        {!turns.length && !busy && <div className="hui-welcome">
          <Sparkles size={32}/><h1>Чем помочь в JobPilot?</h1>
          {["Какие вакансии мне подходят?", "Проверь состояние моих поисков", "Что с моими откликами?",
            "Как улучшить профиль?", "Помоги разобраться с ошибкой"].map(q =>
            <button key={q} onClick={() => {setText(q); input.current?.focus();}}>{q}</button>)}
        </div>}
        {turns.map((turn, i) => <div key={i}>
          <div className="hui-question">{turn.question}</div>
          <div className="hui-answer"><Sparkles size={18}/><div>{turn.message}
            {turn.section !== "none" && !telegram &&
              <div><a className="hui-target" href={sections[turn.section][1]}>{sections[turn.section][0]} →</a></div>}
          </div></div>
          {turn.jobs.map((job, j) => <div className="hui-job" key={j}>
            <strong>{job.title} · {job.company}</strong>
            <small>{job.location} · Совпадение {job.score}/100</small>
            <VacancyReplyLink job={job} telegram={telegram}/>
          </div>)}
        </div>)}
        {busy && <><div className="hui-question">{text}</div><div>Huihui отвечает…</div></>}
      </div>
    </div>
    <div className="hui-bottom">
      {error && <div role="alert">{error}</div>}
      {!!turns.length && <button disabled={busy} onClick={() => {
        if (window.confirm("Очистить историю общего чата в этой вкладке?")) {save([]); setError(""); setText("");}
      }}><SquarePen size={15}/>Новый диалог</button>}
      <div className="hui-compose">
        <textarea ref={input} rows={1} placeholder="Спросите о любой функции JobPilot" aria-label="Сообщение для Huihui"
          value={text} maxLength={1200} disabled={busy} onChange={e => setText(e.target.value)}
          onKeyDown={e => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {e.preventDefault(); void send();}
          }}/>
        <button className="hui-dark" aria-label="Отправить" disabled={!text.trim() || busy} onClick={send}><ArrowUp size={22}/></button>
      </div>
      <small>Huihui видит сводку JobPilot. Изменения и отправку откликов подтверждаете вы.</small>
    </div>
  </>;
}
