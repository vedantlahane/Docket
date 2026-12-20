import { createFileRoute } from "@tanstack/react-router";
import { z } from "zod";
import { SubmitPage } from "@/features/submit/SubmitPage";
import { requireAuthenticated } from "@/lib/route-guards";

const SubmitSearchSchema = z.object({
  resumeClaimId: z.string().optional(),
  batchIds: z.string().optional(),
  mode: z.enum(["guided", "form"]).optional(),
  draftId: z.string().optional(),
});

function SubmitRoutePage() {
  const search = Route.useSearch();
  return (
    <SubmitPage
      resumeClaimId={search.resumeClaimId}
      batchIdsParam={search.batchIds}
      initialMode={search.mode}
      initialDraftId={search.draftId}
    />
  );
}

export const Route = createFileRoute("/submit")({
  validateSearch: (search) => SubmitSearchSchema.parse(search),
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: SubmitRoutePage,
});
