"use client";
import { useCallback, useEffect, useRef, useState } from "react";

type Source = {vacancy_id?: string; vacancy_url?: string; resume_id?: string | null};
type Term = {skill: string; term: string; quote?: string; line?: number; requirement: string;
  modality: string; alternatives: string[]};
type Project = {title: string; steps: string[]};
type Report = {resume: {id: string; filename: string; reason: string}; filename: string;
  vacancy: {title: string; company: string}; matched: Term[]; missing: Term[];
  warnings: string[]; preview_text: string; document_sha256: string;
  project_concept?: Project | null; project_cases?: Project[]; concept_note?: string;
  selection?: {omitted_count: number; words: number; omitted: {section: string; context: string; text: string}[]}};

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
  const prepare = useCallback(async () => {
    setBusy(true); setError(""); setMessage(""); setReport(null);
    try {setReport(await (await request("", {...source, refresh_cases: Boolean(report)})).json());}
    catch (e) {setError(e instanceof Error ? e.message : "Не удалось подготовить CV");}
    finally {setBusy(false);}
  }, [source, request, report]);
  useEffect(() => {
    if (autoPrepare && !started.current) {started.current = true; void prepare();}
  }, [autoPrepare, prepare]);
  async function download() {
    if (!report) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const response = await request(telegram ? "/document" : "/file", {...source,
        resume_id: report.resume.id, document_sha256: report.document_sha256,
        project_cases: report.project_cases || (report.project_concept ? [report.project_concept] : [])});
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
    {busy && <p className="hint" role="status">Готовим CV и два подробных кейса. Первая подготовка может занять до двух минут.</p>}
    {report && <section className="panel padded">
      <h3>CV: {report.vacancy.title}</h3>
      <p>{report.vacancy.company} · Исходное резюме: {report.resume.filename}</p>
      <p className="hint">{report.resume.reason} PDF сокращён под требования вакансии: релевантные задачи и навыки выше, слабосвязанные подробности убраны. Работодатели, должности и даты сохранены.</p>
      {report.selection && <details><summary>Сокращения: {report.selection.omitted_count} · Объём: {report.selection.words} слов</summary>
        <ul>{report.selection.omitted.map((item, i) => <li key={i}><strong>{item.context || item.section}</strong><p>{item.text}</p></li>)}</ul>
      </details>}
      <p role="status">Подтверждено ATS-терминов: {report.matched.length} из {report.matched.length + report.missing.length} распознанных.</p>
      <details><summary>Добавленные ключевые слова и подтверждения</summary>
        {report.matched.length ? <ul>{report.matched.map(term => <li key={term.skill}>
          <strong>{term.term}</strong><p>{term.quote} <small>— строка {term.line} исходного CV</small></p>
        </li>)}</ul> : <p>Подтверждённых совпадений технологий не найдено. Сохранён текст исходного CV.</p>}
      </details>
      {report.missing.length > 0 && <details><summary>Не подтверждено в опыте ({report.missing.length})</summary>
        <ul>{report.missing.map(term => <li key={term.skill}><strong>{term.skill}</strong>
          {term.alternatives.length > 1 ? ` · альтернатива: ${term.alternatives.join(" / ")}`
            : term.modality === "required" ? " · требуется" : term.modality === "preferred" ? " · желательно" : " · упомянуто в вакансии"}
          <p>{term.requirement}</p></li>)}</ul>
      </details>}
      {!(report.project_cases?.length || report.project_concept) && report.concept_note && <p className="hint">{report.concept_note}</p>}
      {(report.project_cases || (report.project_concept ? [report.project_concept] : [])).map(project =>
        <details key={project.title}><summary>{project.title}</summary><ul>{project.steps.map(step => <li key={step}>{step}</li>)}</ul></details>)}
      <details><summary>Просмотреть текст CV</summary><p className="description">{report.preview_text}</p></details>
      {report.warnings.map(warning => <p className="hint" key={warning}>{warning}</p>)}
      <button type="button" className="button primary" disabled={busy} onClick={() => void download()}>
        {telegram ? "Получить CV в боте" : "Скачать CV (PDF)"}</button>
    </section>}
  </div>;
}
