import { useState } from "react";
import {
  useSiteAssistantFeedback,
  type SiteAssistantFeedbackReason,
} from "@/api/siteAssistantApi";

const REASONS: { value: SiteAssistantFeedbackReason; label: string }[] = [
  { value: "incorrect", label: "Incorrect" },
  { value: "did_not_answer", label: "Didn't answer" },
  { value: "outdated", label: "Outdated" },
  { value: "missing_information", label: "Missing information" },
  { value: "other", label: "Other" },
];

const RATING_BUTTON =
  "inline-flex min-h-10 items-center gap-1.5 rounded-lg border px-3 py-1.5 text-sm font-medium aria-pressed:border-brand-navy aria-pressed:bg-brand-mist disabled:opacity-50";
const CHIP =
  "rounded-full border border-slate-300 px-3 py-1 text-sm text-brand-slate hover:bg-brand-mist disabled:opacity-50";

// Thumbs up/down with optional reasons; a failed send restores the controls, never the answer.
export function AssistantFeedback({ answerId }: { answerId: string }) {
  const feedback = useSiteAssistantFeedback();
  const [pickingReason, setPickingReason] = useState(false);
  const sending = feedback.isPending;

  if (feedback.isSuccess) {
    return (
      <p role="status" className="text-sm text-slate-500">
        Thanks for the feedback.
      </p>
    );
  }

  function send(rating: "up" | "down", reason?: SiteAssistantFeedbackReason) {
    feedback.mutate(
      { answer_id: answerId, rating, ...(reason ? { reason } : {}) },
      { onError: () => setPickingReason(false) },
    );
  }

  return (
    <div className="grid gap-2">
      <div role="group" aria-label="Was this answer helpful?" className="flex items-center gap-2">
        <span className="text-sm text-slate-500">Helpful?</span>
        <button
          type="button"
          aria-pressed={false}
          disabled={sending}
          onClick={() => {
            setPickingReason(false);
            send("up");
          }}
          className={`${RATING_BUTTON} border-slate-300 text-brand-navy hover:bg-brand-mist`}
        >
          <span aria-hidden="true">👍</span> Yes
        </button>
        <button
          type="button"
          aria-pressed={pickingReason}
          disabled={sending}
          onClick={() => setPickingReason(true)}
          className={`${RATING_BUTTON} border-slate-300 text-brand-navy hover:bg-brand-mist`}
        >
          <span aria-hidden="true">👎</span> No
        </button>
      </div>
      {pickingReason && (
        <div role="group" aria-label="What was wrong? (optional)" className="flex flex-wrap gap-2">
          {REASONS.map((reason) => (
            <button
              key={reason.value}
              type="button"
              disabled={sending}
              onClick={() => send("down", reason.value)}
              className={CHIP}
            >
              {reason.label}
            </button>
          ))}
          <button
            type="button"
            disabled={sending}
            onClick={() => send("down")}
            className="text-sm text-brand-navy underline hover:opacity-70 disabled:opacity-50"
          >
            Send without a reason
          </button>
        </div>
      )}
    </div>
  );
}
