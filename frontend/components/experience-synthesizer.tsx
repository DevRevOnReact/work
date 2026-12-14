"use client";

import {useEffect, useRef, useState} from "react";

type Anchor = {id: string; period: string; employer: string; text: string};
type Proposal = {id: string; text: string; match: (Anchor & {project: string}) | null};
export type SynthesisPlan = {id: string; gaps: string[]; anchors: Anchor[]};
type Props = SynthesisPlan & {request: (suffix: string, body: unknown) => Promise<Response>;
  disabled: boolean; onSaved: () => void};
type Result = {next: keyof typeof stages | null; proposals: Proposal[];
  research: {brief: string; live: number; sources: {kind: string; url: string; excerpt?: string}[]}};
const stages = {research: "Изучаю источники", scenarios: "Составляю варианты",
  mapping: "Сопоставляю с проектами", writing: "Проверяю формулировки"};

export function ExperienceSynthesizer({id, gaps, anchors, request, disabled, onSaved}: Props) {
  const [results, setResults] = useState<Record<string, Result>>({});
  const [skipped, setSkipped] = useState<string[]>([]);
  const [paused, setPaused] = useState(false);
  const [error, setError] = useState("");
  const [stage, setStage] = useState<keyof typeof stages>("research");
  const [draft, setDraft] = useState<{skill: string; item: Proposal} | null>(null);
  const [saving, setSaving] = useState(false);
  const running = useRef(false);
  const [attempt, setAttempt] = useState(0);
  const skill = gaps.find(s => !results[s] && !skipped.includes(s));

  useEffect(() => {
    if (!skill || paused || draft || running.current) return;
    let active = true;
    // Defer the first request so a StrictMode remount cannot trigger duplicate inference.
    const timer = setTimeout(async () => {
      running.current = true;
      try {
        const result: Result = await (await request("/synthesis", {run_id: id, skill})).json();
        if (!active) return;
        if (result.next) setStage(result.next);
        else {
          setResults(prev => ({...prev, [skill]: result}));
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
  }, [id, skill, stage, paused, draft, request, attempt]);

  return <section className="cv-synthesis" aria-label="Сценарии для Experience">
    <h4>Дополнить Experience · {Object.keys(results).length} из {gaps.length}</h4>
    <p className="hint">Это варианты для проверки. В PDF попадёт только ваш опыт. Текущий CV уже можно скачать.</p>
    {skill && !draft && <div>
      <p role="status">{paused ? "Пауза" : stages[stage]} · {skill}</p>
      <button type="button" className="button" onClick={() => {setError(""); setPaused(!paused);}}>
        {paused ? "Продолжить" : "Приостановить"}</button>
      {paused && <button type="button" className="button" onClick={() => {
        setSkipped(prev => [...prev, skill]); setStage("research"); setError(""); setPaused(false);
      }}>Пропустить {skill}</button>}
    </div>}
    {!skill && skipped.length > 0 && <button type="button" className="button"
      onClick={() => setSkipped([])}>Повторить для {skipped.join(", ")}</button>}
    {Object.entries(results).map(([name, result]) => <details key={name} open={draft?.skill === name || undefined}>
      <summary>{name} · {result.proposals.length} {result.proposals.length === 1 ? "вариант" : result.proposals.length === 0 ? "вариантов" : "варианта"}</summary>
      <details><summary>Как подбирались сценарии</summary>
        <p lang="en">{result.research.brief}</p>
        {!result.research.live && <p className="hint">Использована локальная библиотека примеров.</p>}
        {result.research.sources.map(s => <p key={s.url}>
          <a href={s.url} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">
            {s.kind} · {new URL(s.url).hostname}</a>{s.excerpt ? "" : " · справочный материал"}</p>)}
      </details>
      {!result.proposals.length && <p>После проверки не осталось подходящих новых пунктов.</p>}
      {result.proposals.map(item => <div key={item.id}>
        <p lang="en">{item.text}</p>
        <p className="hint">{item.match ? [item.match.project, item.match.employer, item.match.period].filter(Boolean).join(" · ")
          : "Нужно выбрать проект и период"}</p>
        {draft?.item.id === item.id ? <form onSubmit={async event => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          setSaving(true); setError("");
          try {
            await request("/synthesis/confirm", {run_id: id, skill: name, proposal_id: item.id,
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
