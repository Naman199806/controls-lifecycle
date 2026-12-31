import { PartnerReviewPanel } from "@/features/partners/partners-view";
import { ReviewView } from "@/features/review/review-view";
import { MayRead } from "@/features/access/may-read";

/** /review: the proposals queue, then partner proposals (Copia name matches, SPARETECH conflicts; brief 114). */
export default function ReviewPage() {
  return (
    <>
      <ReviewView />
      <div className="mx-auto mt-4 max-w-[1400px]">
        <MayRead read="/partners"><PartnerReviewPanel /></MayRead>
      </div>
    </>
  );
}
