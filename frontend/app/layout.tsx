import {AccountGate} from "@/components/account";
import type { Metadata } from "next";
import "@fontsource-variable/manrope";
import "./globals.css";
import "./accounts.css";
export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "JobPilot · Поиск работы",
  description: "Вакансии, резюме и отклики в личном пространстве поиска работы",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru">
      <body><AccountGate enabled={!!process.env.LOGIN_PASSWORD}>{children}</AccountGate></body>
    </html>
  );
}
