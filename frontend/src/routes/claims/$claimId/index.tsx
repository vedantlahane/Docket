import { createFileRoute } from "@tanstack/react-router";
import { ClaimPage } from "@/features/claim/ClaimPage";
import { requireAuthenticated } from "@/lib/route-guards";

function ClaimRoutePage() {
  const { claimId } = Route.useParams();
  return <ClaimPage claimId={claimId} />;
}

export const Route = createFileRoute("/claims/$claimId/")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: ClaimRoutePage,
});
