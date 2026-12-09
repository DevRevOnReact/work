"use client";
import { VacancyCV } from "./vacancy-cv";
type Vacancy = { title: string; company: string; location: string; description?: string;
  canonical_url: string; vacancy_id?: string; resume_id?: string };
export function VacancyReplyLink({job, telegram = false}: {job: Vacancy; telegram?: boolean}) {
  const params = new URLSearchParams({view: "assistant"});
  if (job.vacancy_id) params.set("vacancy", job.vacancy_id); else params.set("job", job.canonical_url);
  return <><VacancyCV source={{vacancy_id: job.vacancy_id, vacancy_url: job.canonical_url, resume_id: job.resume_id}} telegram={telegram}/>
    <a className="button" href={`${telegram ? "/telegram" : "/"}?${params}`}
    onClick={() => {
      const context = {version: 2, id: crypto.randomUUID(), vacancy_id: job.vacancy_id,
        vacancy_url: job.canonical_url, resume_id: job.resume_id, title: job.title, company: job.company, location: job.location};
      try { sessionStorage.setItem("jobpilot-vacancy", JSON.stringify(context)); }
      catch { /* The assistant can still be opened and filled in manually. */ }
    }}>Подготовить сообщение</a></>;
}
