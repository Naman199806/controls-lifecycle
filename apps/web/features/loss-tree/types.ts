/** Loss tree and fault-map types (brief 213), straight from the generated API contract. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type Tree = S["LossTreeOut"];
export type TreeNode = S["LossNodeOut"];
export type NodeIn = S["LossNodeIn"];
export type Reason = S["LossReasonOut"];
export type BigLossInfo = S["LossBigLossOut"];
export type Overview = S["LossOverviewOut"];
export type MapLine = S["LossMapLineOut"];
export type MapOp = S["LossMapOpIn"];
export type Unmapped = S["LossUnmappedOut"];
export type UnmappedItem = S["LossUnmappedItem"];
export type Candidate = S["LossCandidateOut"];
export type MapCsv = S["LossMapCsvOut"];
export type Preview = S["LossPreviewOut"];
export type Change = S["LossChangeOut"];
export type ChangeStatus = Change["status"];
export type BigLoss = NodeIn["big_loss"] & string;
export type Suggest = S["LossSuggestOut"];
