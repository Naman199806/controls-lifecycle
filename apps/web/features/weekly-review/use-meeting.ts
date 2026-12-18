"use client";
/** The meeting of a scope and week: opened once, then every change goes to the server and the answer replaces the state. */
import { useCallback, useEffect, useState } from "react";
import * as api from "./meeting-api";
import { moveItem } from "./meeting-logic";
import type { Capture, Meeting, Person, Scope } from "./meeting-types";

export function useMeeting(scope: Scope, week: string | null, authorName: string, enabled = true) {
  const key = `${scope.kind}|${scope.ref}|${scope.plantId ?? ""}|${week ?? ""}`;
  // what was loaded, and for which scope and week: a different key reads as "loading" without resetting state in an effect
  const [got, setGot] = useState<{ key: string; meeting: Meeting | null; error: unknown }>({ key: "", meeting: null, error: null });
  const meeting = got.key === key ? got.meeting : null;
  const error = got.key === key ? got.error : null;
  const setMeeting = useCallback((m: Meeting) => setGot({ key, meeting: m, error: null }), [key]);
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    api.openMeeting({ scope, week, authorName }).then((m) => { if (live) setGot({ key, meeting: m, error: null }); }, (e) => { if (live) setGot({ key, meeting: null, error: e }); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, enabled]);
  const reload = useCallback(async () => { if (meeting) setMeeting(await api.getMeeting(meeting.id)); }, [meeting, setMeeting]);
  const act = useCallback(async (fn: (id: string) => Promise<unknown>) => {
    if (!meeting) return;
    await fn(meeting.id);
    setMeeting(await api.getMeeting(meeting.id));
  }, [meeting, setMeeting]);
  return {
    meeting, error, reload, setMeeting,
    attendance: (people: Person[]) => act((id) => api.setAttendance(id, people)),
    start: () => act((id) => api.startMeeting(id)),
    close: () => act((id) => api.closeMeeting(id)),
    addItem: (title: string, planned = 120) => act((id) => api.addItem(id, title, planned)),
    move: (itemId: string, dir: -1 | 1) => act((id) => api.setOrder(id, moveItem(meeting!.items.map((i) => i.id), itemId, dir))),
    patch: (itemId: string, p: api.ItemPatch) => act((id) => api.patchItem(id, itemId, p)),
    capture: (c: Capture, owner: Person | null) => act((id) => api.addAction(id, c, owner, authorName)),
  };
}

export type MeetingApi = ReturnType<typeof useMeeting>;
