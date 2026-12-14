"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { BoardView } from "@/features/teams/board-view";

function Board() {
  const { token } = useParams<{ token: string }>();
  return <BoardView token={decodeURIComponent(token)} />;
}

export default function BoardPage() {
  return <ErrorBoundary><Suspense fallback={null}><Board /></Suspense></ErrorBoundary>;
}
