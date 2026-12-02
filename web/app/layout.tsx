import type { Metadata } from "next";
import "./style.css";
import "./evidence.css";
import "./research.css";
import "./comparison.css";
import "./opportunities.css";
import "./literature.css";

export const metadata: Metadata = {
  title: "Research Intelligence",
  description: "Manage research projects and inspect the provenance of scientific publications.",
};

export default function Layout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
