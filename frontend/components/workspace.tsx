"use client";
import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Building2, FileText, MessageSquareText, Search, Trophy } from "lucide-react";
import { ReplyAssistant } from "./reply-assistant";
import { useWorkspace } from "@/hooks/use-workspace";
import type { PageName } from "@/lib/types";
import { SearchesView } from "./searches-view";
import { CompaniesView } from "./companies-view";
import { ResumesView } from "./resumes-view";
import { MessageCircle } from "lucide-react";
import { TopVacanciesView } from "./top-vacancies-view";
import { ApplicationPanel } from "./application-panel";

const pages = [
  {key: "assistant" as PageName, label: "Помощник", icon: MessageSquareText, description: "Ответьте рекрутеру и подберите резюме для разговора."},
  {key: "search" as PageName, label: "Поиски", icon: Search, description: "Работа, которая подходит вашему опыту."},
  {key: "top" as PageName, label: "Топ вакансий", icon: Trophy, description: "Категории, диапазоны оценки и подтверждающие сведения по десяти критериям."},
  {key: "companies" as PageName, label: "Компании", icon: Building2, description: "Новые работодатели и люди, с которыми можно познакомиться."},
  {key: "resumes" as PageName, label: "Резюме и профиль", icon: FileText, description: "Ваш опыт и условия — основа каждого поиска."},
];
function Workspace({initialPage, initialApplication}: {initialPage: PageName; initialApplication: string | null}) {
  const state = useWorkspace(initialPage);
  const [application, setApplication] = useState(initialApplication);
  const currentPage = pages.find(page => page.key === state.page)!;
  return <div className="shell"><aside className="sidebar"><div className="brand">jobpilot<span className="brand-dot">.</span></div>
    <div className="nav-label">ВАШ СЛЕДУЮЩИЙ ШАГ</div><nav aria-label="Основная навигация">{pages.map(page =>
      <button key={page.key} className={state.page === page.key ? "active" : ""} aria-current={state.page === page.key ? "page" : undefined}
        onClick={() => {setApplication(null); state.navigate(page.key);}}><page.icon size={18}/><span>{page.label}</span></button>)}
      <button type="button" onClick={() => window.location.assign("/chat")}><MessageCircle size={18}/>Чат с Huihui</button></nav>
    <div className="sidebar-bottom"><span className="local-indicator"/> Локальная версия</div></aside>
    <div className="main-shell"><main><div className="page-heading"><div><div className="eyebrow">JOBPILOT / ВАША КАРЬЕРА</div>
      <h1>{application ? "Отклик" : currentPage.label}</h1><p>{application ? "Вопросы работодателя, подготовленные ответы и результат отправки." : currentPage.description}</p></div></div>
      {state.message && <div className="notice" role="status">{state.message}</div>}
      {(state.error || state.searches.error || state.resumes.error) && <div className="notice error" role="alert">
        {state.error || state.searches.error?.message || state.resumes.error?.message}</div>}
      {application ? <><ApplicationPanel applicationId={application}/><button className="text-button" onClick={() => setApplication(null)}>Вернуться к поискам</button></> : <>
        {state.page === "search" && <SearchesView state={state}/>}
        {state.page === "assistant" && <ReplyAssistant/>}
        {state.page === "top" && <TopVacanciesView state={state}/>}
        {state.page === "companies" && <CompaniesView state={state}/>}
        {state.page === "resumes" && <ResumesView state={state}/>}
      </>}
    </main></div></div>;
}
export function WorkspaceApp({initialPage = "search", initialApplication = null}: {initialPage?: PageName; initialApplication?: string | null}) {
  const [client] = useState(() => new QueryClient({defaultOptions: {queries: {refetchOnWindowFocus: false}}}));
  return <QueryClientProvider client={client}><Workspace initialPage={initialPage} initialApplication={initialApplication}/></QueryClientProvider>;
}
