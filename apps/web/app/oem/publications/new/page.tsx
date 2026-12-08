"use client";
import { EmptyState } from "@/components/ui/primitives";
import { WithOrg } from "@/features/oem/org-context";
import { PublicationEditor } from "@/features/oem/publication-editor";

export default function Page() {
  return (
    <WithOrg>
      {(m, canWrite) => canWrite ? <PublicationEditor m={m} />
        : <EmptyState title="Viewers cannot publish" body="Ask an owner of your organisation for the publisher role." />}
    </WithOrg>
  );
}
