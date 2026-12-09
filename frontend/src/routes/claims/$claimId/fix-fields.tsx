import { createFileRoute } from "@tanstack/react-router";
import { z } from "zod";
import { FixFieldsPage } from "@/features/fix-fields/FixFieldsPage";
import { requireAuthenticated } from "@/lib/route-guards";

const FixFieldsSearchSchema = z.object({
  batchIds: z.string().optional(),
});

function FixFieldsRoutePage() {
  const { claimId } = Route.useParams();
  const search = Route.useSearch();
  return <FixFieldsPage claimId={claimId} batchIdsParam={search.batchIds} />;
}

export const Route = createFileRoute("/claims/$claimId/fix-fields")({
  validateSearch: (search) => FixFieldsSearchSchema.parse(search),
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: FixFieldsRoutePage,
});
