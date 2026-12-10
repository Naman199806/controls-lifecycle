/** Demo use cases (brief 133): five stories grounded in public data, each a guided walkthrough. */
import type { Metadata } from "next";
import { UseCasesList } from "@/features/use-cases";

export const metadata: Metadata = { title: "Use cases" };

export default function UseCasesPage() {
  return <UseCasesList />;
}
