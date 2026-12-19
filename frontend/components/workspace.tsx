"use client";
import {AccountMenu} from "./account";
import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Building2, FileText, MessageCircle, MessageSquareText, Search, Trophy } from "lucide-react";
import { ReplyAssistant } from "./reply-assistant";
import { useWorkspace } from "@/hooks/use-workspace";
import type { PageName } from "@/lib/types";
import { SearchesView } from "./searches-view";
import { CompaniesView } from "./companies-view";
import { ResumesView } from "./resumes-view";
import { VacancyImport } from "./vacancy-import";
import { TopVacanciesView } from "./top-vacancies-view";
import { ApplicationPanel } from "./application-panel";

const pages = [
  {key: "search", label: "Поиски", short: "Поиск", icon: Search},
  {key: "top", label: "Топ вакансий", short: "Топ", icon: Trophy},
  {key: "companies", label: "Компании", short: "Компании", icon: Building2},
  {key: "resumes", label: "Резюме и профиль", short: "Резюме", icon: FileText},
  {key: "assistant", label: "Помощник", short: "Ответы", icon: MessageSquareText},
] as const;
function Workspace({initialPage, initialApplication}: {initialPage: PageName; initialApplication: string | null}) {
  const state = useWorkspace(initialPage);
  const [application, setApplication] = useState(initialApplication);
  const currentPage = pages.find(page => page.key === state.page)!;
  return <div className="shell"><aside className="sidebar"><div className="brand"><span aria-hidden="true"/>JobPilot</div>
    <nav aria-label="Основная навигация">{pages.map(page =>
      <button key={page.key} aria-label={page.label} className={state.page === page.key ? "active" : ""} aria-current={state.page === page.key ? "page" : undefined}
        onClick={() => {setApplication(null); state.navigate(page.key);}}><page.icon size={18}/><span className="wide-label">{page.label}</span><span className="short-label">{page.short}</span></button>)}
      <button type="button" aria-label="Чат с Huihui" onClick={() => window.location.assign("/chat")}><MessageCircle size={18}/>
        <span className="wide-label">Чат с Huihui</span><span className="short-label">Чат</span></button>
    </nav></aside>
    <div className="main-shell"><main><div className="page-heading">
      <h1>{application ? "Отклик" : state.page === "search" ? "Вакансии" : currentPage.label}</h1>
      <AccountMenu/>
      <VacancyImport resumes={state.resumes} onUpload={() => {setApplication(null); state.navigate("resumes");}}/>
    </div>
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
