"use client";
/**
 * Saving the drawing: autosave as a draft, the clash with someone else's save (brief 324), publish and restore. The editor
 * says what the drawing is now (`change`) and takes a different one when a version is loaded (`onLoad`).
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { getVersion, listVersions, nameVersion, publish, restore, saveDraft, updateDraft, type openEditor } from "./api";
import { drawingFrom } from "./logic";
import { createDraftWriter, createSaver, isClash, type SaveState } from "./saver";
import type { Drawing, Issue, Saved, Version } from "./types";

export const AUTOSAVE_MS = 5000;

export function useSaving({ lineId, initial, shown, current, onLoad }: {
  lineId: string; initial: Awaited<ReturnType<typeof openEditor>>;
  /** The drawing the editor opened with. */
  shown: Drawing;
  /** The drawing as it is now. */
  current: () => Drawing;
  onLoad: (d: Drawing) => void;
}) {
  const first = initial.saved;
  const [opened, setOpened] = useState<Version | null>(first?.layout ?? null);
  // What the server said about one drawing; it says nothing about a drawing changed since.
  const [checked, setChecked] = useState<{ of: Drawing; issues: Issue[] }>({ of: shown, issues: first?.issues ?? [] });
  const [versions, setVersions] = useState(initial.versions);
  const [save, setSave] = useState<SaveState>({ kind: "idle" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState("");
  // Brief 324: the newer draft someone saved over ours, until the person chooses what to do.
  const [theirs, setTheirs] = useState<Version | null>(null);

  const refresh = useCallback(() => { listVersions(lineId).then(setVersions).catch(() => {}); }, [lineId]);
  // The draft being worked on: autosave writes over it. None after publishing, so the next change starts a new one.
  const [draft] = useState(() => {
    const newest = first && first.layout.version === initial.versions[0]?.version ? first.layout : initial.versions[0];
    return createDraftWriter(first?.layout.status === "draft" ? first.layout.version : null, newest ?? { version: 0, revision: 0 }, {
      create: (v: Drawing, seen) => saveDraft(lineId, v, seen), update: (n, v, revision) => updateDraft(lineId, n, v, revision),
    });
  });
  const saver = useMemo(() => createSaver<Drawing, Saved & { of: Drawing }>({
    save: async (v) => ({ ...(await draft.write(v)), of: v }), delay: AUTOSAVE_MS,
    onState: (s) => {
      setSave(s);
      if (s.kind === "failed" && isClash(s.error)) listVersions(lineId).then((v) => { setVersions(v); setTheirs(v[0] ?? null); }).catch(() => {});
    },
    onSaved: (s) => { setOpened(s.layout); setChecked({ of: s.of, issues: s.issues }); refresh(); },
  }), [draft, refresh, lineId]);

  // Leaving the page: save what is waiting; closing the tab before that asks first.
  useEffect(() => {
    const ask = (e: BeforeUnloadEvent) => { if (saver.dirty()) e.preventDefault(); };
    window.addEventListener("beforeunload", ask);
    return () => { window.removeEventListener("beforeunload", ask); if (saver.dirty()) void saver.flush().catch(() => {}); };
  }, [saver]);

  const change = useCallback((d: Drawing) => { setNotice(""); setError(null); saver.change(d); }, [saver]);

  const load = (s: Saved) => {
    saver.reset();
    draft.use(s.layout.status === "draft" ? s.layout.version : null, s.layout);
    const next = drawingFrom(s.layout);
    onLoad(next);
    setOpened(s.layout);
    setChecked({ of: next, issues: s.issues });
  };

  const run = async (job: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setNotice("");
    try { await job(); } catch (e) { if (!isClash(e)) setError(e); } finally { setBusy(false); refresh(); }
  };

  return {
    opened, versions, save, busy, error, notice, theirs, checked, change,
    dirty: () => saver.dirty(),
    unpublished: save.kind === "unsaved" || save.kind === "failed" || save.kind === "saving" || opened?.status === "draft",
    status: save.kind === "saving" ? "Saving draft…" : save.kind === "unsaved" ? "Unsaved changes" : save.kind === "failed" ? "Not saved"
      : !opened ? "Nothing saved yet" : opened.status === "draft" ? `Draft saved as version ${opened.version}` : `Published version ${opened.version}`,
    saveNow: () => run(async () => { await saver.flush(); }),
    /** Saves what is waiting and says what publishing would publish (brief 353). */
    prepare: async () => {
      const saved = await saver.flush();
      const version = saved?.layout.version ?? opened?.version;
      if (!version) throw new Error("Nothing is saved yet.");
      return { version, drawing: current(), issues: saved?.issues ?? checked.issues };
    },
    publish: (version: number) => run(async () => {
      await saver.flush();
      const published = await publish(lineId, version);
      // Someone else's draft, sent to be published: show what is published now.
      if (version === opened?.version) { setOpened(published); draft.use(null); }
      else load({ layout: published, issues: [] });
      setNotice(`Version ${version} is published.`);
    }),
    /** Back to the version published before: copied into a new one and published, in one press. */
    goBack: (version: number) => run(async () => {
      await saver.flush();
      const copy = await restore(lineId, version);
      const published = await publish(lineId, copy.layout.version);
      load({ layout: published, issues: [] });
      setNotice(`Back to version ${version}: it is published as version ${published.version}.`);
    }),
    name: (version: number, name: string, note: string) => run(async () => { await nameVersion(lineId, version, name, note); }),
    say: (message: string) => setNotice(message),
    restore: (version: number) => run(async () => {
      await saver.flush();
      load(await restore(lineId, version));
      setNotice(`Version ${version} restored as a new draft. Publish it to use it.`);
    }),
    keepMine: () => run(async () => {
      draft.use(null, theirs!);
      setTheirs(null);
      saver.change(current());
      const saved = await saver.flush();
      if (saved) setNotice(`Your changes are saved as a new draft, version ${saved.layout.version}. Theirs stays in the history.`);
    }),
    // A newest version that was already published has no draft to write over: the next change starts one.
    loadTheirs: () => run(async () => {
      load(await getVersion(lineId, theirs!.version));
      setTheirs(null);
    }),
  };
}

export type Saving = ReturnType<typeof useSaving>;
