"use client";
/** /it-review: the signed-in IT self-check (brief 276). The reviewer's link keeps living at /it-review/[token]. */
import { SelfCheckPage } from "@/features/it-review";
import { MayRead, NotForYou } from "@/features/access/may-read";

export default function Page() {
  return <MayRead read="/security/self-check" otherwise={<NotForYou why="off" />}><SelfCheckPage /></MayRead>;
}
