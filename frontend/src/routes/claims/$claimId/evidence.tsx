import { createFileRoute } from "@tanstack/react-router";
import { z } from "zod";
import { EvidencePage } from "@/features/evidence/EvidencePage";
import { requireAuthenticated } from "@/lib/route-guards";

const EvidenceSearchSchema = z.object({
  anchor: z.string().optional(),
});

function EvidenceRoutePage() {
  const { claimId } = Route.useParams();
  const search = Route.useSearch();
  return <EvidencePage claimId={claimId} anchor={search.anchor} />;
}

export const Route = createFileRoute("/claims/$claimId/evidence")({
  validateSearch: (search) => EvidenceSearchSchema.parse(search),
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: EvidenceRoutePage,
});
