export type Filters = {
  direction?: string;
  title: string; keywords: string; exclude: string; skills: string; company: string;
  location: string; salary_text: string; employment_type: string; seniority: string;
  work_mode: string; salary: string; provider: string; eligibility: string;
  min_score: number; posted_days: number; skills_mode: string; keywords_mode: string; sort: string;
};
export type JobResult = {
  review_reason?: "unconfirmed_access" | "unconfirmed_tasks";
  vacancy_id?: string; search_id?: string; resume_id?: string; category?: string; pool?: string;
  score_min?: number; score_max?: number; discovered_at?: string; verified_at?: string | null;
  updated_at?: string | null; verification_status?: string; regions?: string[];
  application_url?: string; publication_kind?: "published" | "updated"; expires_at?: string | null;
  title: string; company: string; location: string; salary: string | null; provider: string;
  canonical_url: string; published_at: string | null; score: number; eligibility: string;
  description: string; explanation: MatchExplanation;
};
export type MatchExplanation = {
  source_update?: string;
  scoring_status?: string;
  active_resume_id?: string; resume_filename?: string; direction?: string; scoring_version?: string;
  category?: string; category_reason?: string; score_min?: number; score_max?: number; evaluated_criteria?: number;
  description_quality?: {level: string; complete: boolean}; major_gaps?: string[]; uncertainties?: string[];
  top_matches?: {criterion: string; match: string; resume: {quote: string; source?: string; line?: number}}[];
  blockers?: string[]; criteria?: {key: string; label: string; score: number; score_min?: number; score_max?: number;
    max_score?: number; reason: string; needs?: string[]; evidence?: {quote?: string; resume?: {quote: string; line?: number}}[]}[];
  constraints?: {category: string; status: string; quote: string; reason: string; candidate_evidence: string}[];
};
export type SavedSearch = {
  id: string; name: string; resume_id: string; enabled: boolean; status: string;
  started_at: string | null; completed_at: string | null; filters: Filters;
  result_count: number; errors: string[];
  progress?: SearchProgress; next_run_at?: string | null; schedule_timezone?: string;
};
export type SearchProgress = {
  complete?: boolean; search_window_days?: number; unique_vacancies?: number; unknown_dates?: number; duplicates?: number;
  selection?: Record<string, number>;
  source_diagnostics?: Record<string, {provider: string; company: string; complete: boolean; pages?: number;
    requests?: number; cached?: boolean; error?: string; stops?: {query?: string; reason: string; page?: number}[]}>;
  integrations?: Record<string, {mode: string; automatic_discovery: boolean; reason: string}>;
  stage?: string; message?: string; updated_at?: string; done?: number; total?: number;
  matched?: number; fetched?: number; fresh?: number; failures?: number;
  events?: {at: string; message: string; level: string}[];
};
export type CompanyDiscovery = {
  id: string; country: string; page: number; status: string; progress: SearchProgress;
  started_at: string; completed_at: string | null;
  result: {found?: number; added?: number; errors?: string[]; next_page?: number | null};
};
export type SearchDetail = SavedSearch & {results: JobResult[]};
export type SearchInput = Pick<SavedSearch, "name" | "resume_id" | "enabled" | "filters">;
export type Resume = {sha256?: string; search_defaults?: {
  name: string; headline: string; years?: number; location?: string; filters: Filters;
} | null; active?: boolean; id: string; filename: string; variant: string; text_length: number; parse_warnings: string[]};
export type Source = {id: string; company: string; provider: string; board: string; enabled: boolean; error: string | null};
export type Lead = {id: string; name: string; company: string; location: string; profile_url: string; notes: string};
export type Company = {
  id: string; name: string; careers_url: string; sources: Source[]; contacts: Lead[];
  signals: {kind: string; url: string; note: string; location: string; country?: string; checked_at: string; confidence: string; rank?: number}[];
};
export type TopVacancy = Omit<JobResult, "description" | "explanation"> & {explanation?: MatchExplanation;
  id: string; resume_filename: string; search_name: string; publication_label?: string; favorite: boolean;
};
export type TopVacancies = {window_hours: number; min_score: number; total: number; items: TopVacancy[]; region_counts?: Record<string, number>; all_count?: number};
export type PageName = "search" | "top" | "companies" | "resumes" | "assistant";
export type AutomationSettings = {
  enabled: boolean; mode: "manual" | "assisted" | "autonomous"; auto_apply: boolean;
  min_score: number; daily_limit: number; authorized_domains: string[]; excluded_companies: string[];
  required_approval_categories: string[]; supported_domains: string[]; browser_available: boolean; browser_headless: boolean;
};
export type ApplicationDetail = {
  id: string; job_id: string; state: string; attention: string | null; mode: string;
  progress: {step?: string; message?: string; question?: string; questions?: string[]; browser_status?: string; blocked_host?: string; resume_filename?: string;
    retry_at?: string | null; retry_count?: number; error_code?: string | null;
    events?: {at?: string; message: string; level?: string; step?: string}[]};
  resume_id: string | null; generated_resume_url: string | null; application_url?: string | null;
  answers: {question: string; answer: string; evidence?: unknown}[];
  handoff: {question: string; answer: string | null; options: string[]}[];
  answer_fields: {id: string; question: string; answer: string; options: string[]; required: boolean}[];
  answer_token: string;
  job: {company: string; title: string; canonical_url: string};
  submit_intent_at: string | null; submitted_at: string | null;
  approval_token: string | null; screenshot_url: string | null;
};
export type ApplicationSummary = Pick<ApplicationDetail, "id" | "state" | "job">;
