"use client";

import {useEffect, useRef, useState} from "react";

type Anchor = {id: string; period: string; employer: string; text: string};
type Proposal = {id: string; text: string; skill?: string; model?: string; covers?: string[]; match: (Anchor & {project: string}) | null};
export type SynthesisPlan = {id: string; gaps: string[]; anchors: Anchor[]; compare?: boolean; startTime?: number; instant?: Proposal[]};
type Props = SynthesisPlan & {request: (suffix: string, body: unknown) => Promise<Response>;
  disabled: boolean; onSaved: () => void; onCases: () => Promise<void>};
type Result = {next: keyof typeof stages | null; proposals: Proposal[]; models?: string[];
  research: {brief: string; live: number; sources: {kind: string; url: string; excerpt?: string}[]}};
const stages = {research: "Изучаю источники", scenarios: "Составляю варианты",
  mapping: "Сопоставляю с проектами", writing: "Проверяю формулировки"};

export function ExperienceSynthesizer({id, gaps, anchors, request, disabled, onSaved, onCases, compare, startTime, instant}: Props) {
  const rebuild = useRef(onCases);
  useEffect(() => {rebuild.current = onCases;}, [onCases]);
  const ready = "Сценарии по вашим проектам";
  const [results, setResults] = useState<Record<string, Result>>((): Record<string, Result> => instant?.length ?
    {[ready]: {proposals:instant, next:null, research:{brief:"",live:0,sources:[]}}} : {});
  const [skipped, setSkipped] = useState<string[]>([]);
  const [paused, setPaused] = useState(false);
  const [error, setError] = useState("");
  const [stage, setStage] = useState<keyof typeof stages>("research");
  const [draft, setDraft] = useState<{skill: string; item: Proposal} | null>(null);
  const [saving, setSaving] = useState(false);
  const running = useRef(false);
  const [attempt, setAttempt] = useState(0);
  const [selected, setSelected] = useState(gaps[0]);
  const [detail, setDetail] = useState("");
  const group = "Подбор под вакансию";
  const batch = !!compare && !results[group];
  const skill = compare ? (batch ? gaps[0] : detail) : gaps.find(s => !results[s] && !skipped.includes(s));

  useEffect(() => {
    if (!skill || paused || draft || running.current) return;
    let active = true;
    // Defer the first request so a StrictMode remount cannot trigger duplicate inference.
    const timer = setTimeout(async () => {
      running.current = true;
      try {
        const budget = Math.max(0, Math.min(103, 174 - Math.ceil((Date.now() - (startTime || Date.now())) / 1000)));
        const result: Result = await (await request("/synthesis", {run_id: id, skill,
          ...(batch ? {compare:true,budget} : {})})).json();
        if (!active) return;
        if (result.next) setStage(result.next);
        else {
          if (result.proposals.length) await rebuild.current();
          if (!active) return;
          setResults(prev => ({...prev, [batch ? group : skill]: result}));
          setDetail("");
          setStage("research");
        }
      } catch (e) {
        if (active) {
          setError(e instanceof Error ? e.message : "Не удалось выполнить подбор.");
          setPaused(true);
        }
      } finally {
        running.current = false;
        // Pausing during inference cannot cancel a server-side model call. Resume from its cache.
        if (!active) setAttempt(value => value + 1);
      }
    }, 150);
    return () => {active = false; clearTimeout(timer);};
  }, [id, skill, stage, paused, draft, request, attempt, batch, startTime]);

  return <section className="cv-synthesis" aria-label="Сценарии для Experience">
    <h4>Дополнить Experience {!compare && <>· {Object.keys(results).length} из {gaps.length}</>}</h4>
    <p className="hint">Кейсы с привязкой к месту работы добавляются в PDF автоматически. Ручное сохранение нужно только для базы опыта.</p>
    {skill && !draft && <div>
      <p role="status">{paused ? "Пауза" : batch ? "Подбираю кейсы с Huihui Qwen и Gemma" : stages[stage]} · {batch ? "Вся вакансия" : skill}</p>
      <button type="button" className="button" onClick={() => {setError(""); setPaused(!paused);}}>
        {paused ? "Продолжить" : "Приостановить"}</button>
      {paused && compare && <button type="button" className="button" onClick={()=>{
        if (batch) setResults(prev=>({...prev,[group]:{models:[],proposals:[],next:null,research:{live:0,brief:"",sources:[]}}}));
        setDetail(""); setStage("research"); setPaused(false); setError("");
      }}>К выбору технологии</button>}
      {paused && !compare && <button type="button" className="button" onClick={() => {
        setSkipped(prev => [...prev, skill]); setStage("research"); setError(""); setPaused(false);
      }}>Пропустить {skill}</button>}
    </div>}
    {!skill && skipped.length > 0 && <button type="button" className="button"
      onClick={() => setSkipped([])}>Повторить для {skipped.join(", ")}</button>}
    {compare && !skill && !draft && <div>
      <select aria-label="Технология для подробного разбора" value={selected} onChange={e=>setSelected(e.target.value)}>
        {gaps.map(s=><option key={s}>{s}</option>)}
      </select>
      <button type="button" className="button" disabled={disabled || !!results[selected]}
        onClick={()=>{setDetail(selected);setPaused(false);setError("");}}>Разобрать отдельно в Qwen</button>
    </div>}
    {Object.entries(results).map(([name, result]) => <details key={name} open={name===ready || name===group || draft?.skill === name || undefined}>
      <summary>{name} · {result.proposals.length} {result.proposals.length === 1 ? "вариант" : result.proposals.length === 0 ? "вариантов" : "варианта"}</summary>
      {name===ready ? <p className="hint">Проверьте, какие технологии и механизмы вы действительно применяли. Текст можно отредактировать.</p> :
      result.models ? <p className="hint">Ответили {result.models.length} из 2 моделей. {result.proposals.length > 0 && "Первый вариант лучше всего соответствует задаче и проекту по оценке JobPilot."}</p> :
      <details><summary>Как подбирались сценарии</summary>
        <p lang="en">{result.research.brief}</p>
        {!result.research.live && <p className="hint">Использована локальная библиотека примеров.</p>}
        {result.research.sources.map(s => <p key={s.url}>
          <a href={s.url} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">
            {s.kind} · {new URL(s.url).hostname}</a>{s.excerpt ? "" : " · справочный материал"}</p>)}
      </details>}
      {!result.proposals.length && <p>После проверки не осталось подходящих новых пунктов.</p>}
      {result.proposals.map(item => <div key={item.id}>
        {item.model && <strong>{item.covers?.join(" · ")} · {item.model}</strong>}
        {name===ready && item.match && <p className="hint">Исходная задача · {item.match.text}</p>}
        <p lang="en">{item.text}</p>
        <p className="hint">{item.match ? [item.match.project, item.match.employer, item.match.period].filter(Boolean).join(" · ")
          : "Нужно выбрать проект и период"}</p>
        {draft?.item.id === item.id ? <form onSubmit={async event => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          setSaving(true); setError("");
          try {
            await request("/synthesis/confirm", {run_id: id, skill: item.skill || name, proposal_id: item.id,
              ...(item.model ? {compare:true} : {}),
              anchor: data.get("anchor"), project: data.get("project"), text: data.get("text"),
              confirmed: data.get("confirmed") === "on"});
            onSaved();
          } catch (e) {
            setError(e instanceof Error ? e.message : "Не удалось сохранить опыт.");
            setSaving(false);
          }
        }}>
          <label>Место работы и исходная задача
            <select required name="anchor" defaultValue={item.match?.id || ""} style={{maxWidth: "100%"}}>
              <option value="">Выберите задачу</option>
              {anchors.map(a => <option value={a.id} key={a.id}>{a.employer} · {a.period} · {a.text}</option>)}
            </select></label>
          <label>Проект<input name="project" required maxLength={100} defaultValue={item.match?.project || ""}/></label>
          <label>Реализация на английском<textarea lang="en" name="text" required minLength={20} maxLength={400}
            rows={5} defaultValue={item.text}/></label>
          <label><input type="checkbox" name="confirmed" required/> Я выполнял эту работу в указанном проекте и периоде</label>
          <button type="submit" className="button primary" disabled={disabled || saving}>Сохранить и пересобрать CV</button>
          <button type="button" className="button" disabled={saving} onClick={() => {setDraft(null); setError("");}}>Отмена</button>
        </form> : <button type="button" className="button" disabled={disabled || !!draft}
          onClick={() => {setError(""); setDraft({skill: name, item});}}>Проверить и дополнить</button>}
      </div>)}
    </details>)}
    {error && <p className="notice error" role="alert">{error}</p>}
  </section>;
}
