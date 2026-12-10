/** One demo use case (brief 133): the situation, the walkthrough through real screens, the result and its sources. */
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { USE_CASES, UseCaseWalkthrough, findUseCase } from "@/features/use-cases";

export function generateStaticParams() {
  return USE_CASES.map((u) => ({ id: u.id }));
}

export async function generateMetadata({ params }: { params: Promise<{ id: string }> }): Promise<Metadata> {
  const u = findUseCase((await params).id);
  return { title: u ? `${u.title} · Use cases` : "Use case" };
}

export default async function UseCasePage({ params }: { params: Promise<{ id: string }> }) {
  const u = findUseCase((await params).id);
  if (!u) notFound();
  return <UseCaseWalkthrough u={u} />;
}
