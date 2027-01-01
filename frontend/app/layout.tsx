import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = { title: "動作比較", description: "比較示範與本人的健身動作" };

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-Hant">
      <body>{children}</body>
    </html>
  );
}
