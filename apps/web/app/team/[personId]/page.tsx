"use client";
import { useParams } from "next/navigation";
import { PrepView } from "@/features/my-team/prep-view";

/** /team/<person>: 1:1 prep (brief 226). */
export default function PrepPage() {
  const { personId } = useParams<{ personId: string }>();
  return <PrepView key={personId} personId={personId} />;
}
