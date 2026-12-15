"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import {ExperienceSynthesizer, type SynthesisPlan} from "./experience-synthesizer";

type Source = {vacancy_id?: string; vacancy_url?: string; resume_id?: string | null};
type Term = {skill: string; term: string; quote?: string; line?: number; requirement: string;
  modality: string; alternatives: string[]};
type ExperienceEdit = {source_id: string; employer: string; text: string};
type Report = {resume: {id: string; filename: string; reason: string}; filename: string;
  vacancy: {title: string; company: string}; matched: Term[]; included?: Term[];
  warnings: string[]; preview_text: string; document_sha256: string; auto_count?: number; snapshot?: string;
  experience_edits?: ExperienceEdit[]; concept_note?: string;
  pipeline?: Partial<SynthesisPlan> & {retrieved: number; cases?: {employer: string; project: string; text: string; sources: string[]}[];
    mandatory_coverage?: {covered: number; total: number;
      requirements: {label: string; scenario: string; matches: number[]}[];
      bullets: {employer: string; bullet: string; practical: boolean; sources: string[]}[]};
    matrix: {requirement: string; modality: string; demonstrated: boolean;
    matches: {employer: string; bullet: string; sources: string[]; exact: boolean}[]}[]};
  quality?: {pages: number; words: number; minimum: number;
    criteria: {key: string; label: string; score: number; details: string}[]};
  selection?: {omitted_count: number; words: number; project_placements?: {project: string; target: string}[];
    omitted: {section: string; context: string; text: string}[]}};

export function VacancyCV({source, telegram = false, autoPrepare = false}: {
  source: Source; telegram?: boolean; autoPrepare?: boolean;
}) {
  return <CV key={JSON.stringify([source.vacancy_id, source.vacancy_url, source.resume_id, telegram])}
    source={source} telegram={telegram} autoPrepare={autoPrepare}/>;
}

function CV({source, telegram, autoPrepare}: {source: Source; telegram: boolean; autoPrepare: boolean}) {
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const started = useRef(false);
  const generation = useRef(0);
  const startTime = useRef(0);
  const base = telegram ? "/api/telegram-assistant/cv" : "/api/backend/assistant/cv";
  const request = useCallback(async (suffix: string, body: unknown) => {
    const headers = new Headers({"Content-Type": "application/json"});
    if (telegram) {
      const signature = window.Telegram?.WebApp?.initData;
      if (!signature) throw new Error("Откройте вакансию из своего Telegram-бота.");
      headers.set("X-Telegram-Init-Data", signature);
    }
    const response = await fetch(base + suffix, {method: "POST", headers, body: JSON.stringify(body), cache: "no-store"});
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(typeof data.detail === "string" ? data.detail : "Не удалось подготовить CV. Попробуйте ещё раз.");
    }
    return response;
  }, [base, telegram]);
  const prepare = useCallback(async (confirmedResume?: string) => {
    startTime.current = Date.now();
    setBusy(true); setError(""); setMessage(""); setReport(null);
    try {
      const next: Report = await (await request("", {...source, resume_id: confirmedResume || source.resume_id,
        huihui_only:true, auto_cases:true, refresh_cases:true, variation:generation.current++})).json();
      setReport(next);
      if (report && report.preview_text === next.preview_text)
        setMessage("Генерация завершилась. Текст совпал с предыдущей версией.");
      else if (confirmedResume) setMessage("Сценарий сохранён в опыте. CV пересобрано с учётом новой записи.");
    }
    catch (e) {setError(e instanceof Error ? e.message : "Не удалось подготовить CV");}
    finally {setBusy(false);}
  }, [source, request, report]);
  useEffect(() => {
    if (autoPrepare && !started.current) {started.current = true; void prepare();}
  }, [autoPrepare, prepare]);
  async function rebuildCases() {
    if (!report) return;
    const run = report.pipeline?.id;
    setBusy(true);
    try {
      const next: Report = await (await request("", {...source, auto_cases:true, resume_id:report.resume.id,
        experience_edits:report.experience_edits || []})).json();
      setReport(prev => prev?.pipeline?.id===run && next.pipeline ?
        {...next,snapshot:next.pipeline.id,pipeline:{...next.pipeline,id:run}} : prev);
    } finally {setBusy(false);}
  }
  async function download() {
    if (!report) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const response = await request(telegram ? "/document" : "/file", {...source,
        resume_id: report.resume.id, document_sha256: report.document_sha256, huihui_only:true,
        ...(report.auto_count ? {auto_cases:true,case_snapshot:report.snapshot || report.pipeline?.id} : {}),
        experience_edits: report.experience_edits || []});
      if (telegram) {setMessage("CV отправлено вам в личный чат с ботом."); return;}
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url; link.download = report.filename;
      document.body.appendChild(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (e) {setError(e instanceof Error ? e.message : "Не удалось скачать CV");}
    finally {setBusy(false);}
  }
  return <div className="vacancy-cv" aria-label="CV под вакансию">
    <button type="button" className="button" disabled={busy} onClick={() => void prepare()}>
      {busy ? "Готовим CV…" : report ? "Создать CV заново" : "Создать CV под вакансию"}</button>
    {error && <p className="notice error" role="alert">{error}</p>}
    {message && <p className="notice" role="status">{message}</p>}
    {busy && <p className="hint" role="status">Готовим CV с Huihui по выбранному резюме и вакансии. Подготовка может занять до двух минут.</p>}
    {report && <section className="panel padded">
      <h3>CV: {report.vacancy.title}</h3>
      <p>{report.vacancy.company} · Исходное резюме: {report.resume.filename}</p>
      <p className="hint">{report.resume.reason} Навыки и формулировки опыта адаптированы под требования вакансии. Работодатели, должности и даты сохранены.</p>
      {report.pipeline?.mandatory_coverage && (() => {
        const audit = report.pipeline.mandatory_coverage;
        return <details className="cv-quality">
          <summary>Обязательные задачи в Experience · {audit.covered} из {audit.total}</summary>
          <ul>{audit.requirements.map(row => <li key={row.label}>
            <strong>{row.label}</strong>
            {row.matches.length ? row.matches.map(i => <p key={i}>{audit.bullets[i].bullet}</p>)
              : <p>Уточните проект и способ реализации. Ориентир для подтверждения — {row.scenario}</p>}
          </li>)}</ul>
          <details><summary>Проверка каждого пункта</summary>
            {audit.bullets.map((b,i) => <p key={i}><strong>{!b.practical ? "Уточнить механизм" :
              b.sources.length ? "Есть реализация и источник" : "Уточнить источник"}</strong> · {b.bullet}</p>)}
          </details>
        </details>;
      })()}
      {report.pipeline?.id && report.pipeline.gaps?.length && report.pipeline.anchors?.length ?
        <ExperienceSynthesizer key={report.pipeline.id} id={report.pipeline.id} gaps={report.pipeline.gaps}
          compare={report.pipeline.compare} startTime={startTime.current} instant={report.pipeline.instant} onCases={rebuildCases}
          anchors={report.pipeline.anchors} request={request} disabled={busy}
          onSaved={() => void prepare(report.resume.id)}/> : null}
      {report.pipeline?.cases?.map(item => <details className="cv-quality" key={item.employer}>
        <summary>Кейс · {item.project}</summary>
        <strong>{item.employer}</strong>
        <p lang="en">{item.text}</p>
        <button type="button" className="button" onClick={async () => {
          try {await navigator.clipboard.writeText(item.text); setMessage("Кейс скопирован");}
          catch {setError("Скопируйте текст кейса вручную. Буфер обмена недоступен.");}
        }}>Скопировать кейс</button>
        <details><summary>Из каких фактов собран</summary>
          <ul lang="en">{item.sources.map(source => <li key={source}>{source}</li>)}</ul>
        </details>
      </details>)}
      {report.quality && <details className="cv-quality"><summary>Редакционная оценка CV · {report.quality.pages} стр.</summary>
        <p className="hint">JobPilot оценивает CV по {report.quality.criteria.length} критериям. Оценки не предсказывают решение работодателя.</p>
        <ul>{report.quality.criteria.map(criterion => <li key={criterion.key}>
          <strong>{criterion.label}: {criterion.score}/10</strong><p>{criterion.details}</p>
        </li>)}</ul>
      </details>}
      {report.selection && <details><summary>Сокращения: {report.selection.omitted_count} · Объём: {report.selection.words} слов</summary>
        <ul>{report.selection.omitted.map((item, i) => <li key={i}><strong>{item.context || item.section}</strong><p>{item.text}</p></li>)}</ul>
      </details>}
      <p role="status">В CV включено терминов вакансии: {(report.included || report.matched).length}.</p>
      {report.pipeline && <details>
        <summary>Примеры в Experience · {report.pipeline.matrix.filter(r => r.demonstrated && r.modality === "required").length} из {report.pipeline.matrix.filter(r => r.modality === "required").length} обязательных технологий</summary>
        <p className="hint">Учитываются только пункты с описанием реализации. Список Skills в расчёт не входит.</p>
        <ul>{report.pipeline.matrix.map(row => <li key={row.requirement}>
          <strong>{row.requirement}</strong> · {row.modality === "required" ? "Обязательно" : row.modality === "preferred" ? "Желательно" : "В описании"}
          {row.demonstrated ? row.matches.filter(m => m.exact && m.sources.length).map(m =>
            <p key={m.employer + m.bullet}><strong>{m.employer}</strong><br/>{m.bullet}</p>) :
            <p className="hint">Отдельный пример реализации не найден.</p>}
        </li>)}</ul>
      </details>}
      <details><summary>Навыки под вакансию</summary>
        {(report.included || report.matched).length ? <ul>{(report.included || report.matched).map(term =>
          <li key={term.skill}><strong>{term.term}</strong></li>)}</ul> : <p>CV адаптировано по описанию задач вакансии.</p>}
      </details>
      {!!report.auto_count && <p role="status">В Experience автоматически добавлено кейсов: {report.auto_count}.
        Это сгенерированные сценарии. Оценка исходного опыта и база профиля не менялись.</p>}
      <details><summary>Просмотреть текст CV</summary><p className="description">{report.preview_text}</p></details>
      {report.warnings.map(warning => <p className="hint" key={warning}>{warning}</p>)}
      <button type="button" className="button primary" disabled={busy} onClick={() => void download()}>
        {telegram ? "Получить CV в боте" : "Скачать CV (PDF)"}</button>
    </section>}
  </div>;
}
