import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = { title: "AI Agent World — Build beyond limits", description: "Create, orchestrate and explore intelligent agents in a living digital world." };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) { return <html lang="en"><body>{children}</body></html>; }
