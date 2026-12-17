import {useCallback} from "react";
import {ApiError} from "@/lib/api";
import type {Report, Source} from "./vacancy-cv";

export function useAssistantRequest(telegram: boolean, prefix = "") {
  const base = telegram ? "/api/telegram-assistant" : "/api/backend/assistant";
  const request = useCallback(async (suffix: string, body: unknown, signal?: AbortSignal) => {
    const headers = new Headers({"Content-Type": "application/json"});
    if (telegram) {
      const signature = window.Telegram?.WebApp?.initData;
      if (!signature) throw new Error("Откройте вакансию из своего Telegram-бота.");
      headers.set("X-Telegram-Init-Data", signature);
    }
    const response = await fetch(base + prefix + suffix, {method: "POST", headers, signal, body: JSON.stringify(body), cache: "no-store"});
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new ApiError(response.status, typeof data.detail === "string" ? data.detail : "Не удалось получить ответ. Попробуйте ещё раз.");
    }
    return response;
  }, [base, prefix, telegram]);
  return request;
}

export function useCVRequest(telegram: boolean) {
  return useAssistantRequest(telegram, "/cv");
}

export async function downloadCV(request: ReturnType<typeof useCVRequest>, telegram: boolean,
  source: Source, report: Report) {
  const response = await request(telegram ? "/document" : "/file", {...source,
    resume_id: report.resume.id, document_sha256: report.document_sha256, huihui_only:true,
    ...(report.auto_count || report.chat ? {auto_cases:true,case_snapshot:report.snapshot || report.pipeline?.id} : {}),
    experience_edits: report.experience_edits || []});
  if (telegram) return "CV отправлено вам в личный чат с ботом.";
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url; link.download = report.filename;
  document.body.appendChild(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
  return "";
}
