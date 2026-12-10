import { createFileRoute } from "@tanstack/react-router";
import { TracePage } from "@/features/trace/TracePage";
import { requireAuthenticated } from "@/lib/route-guards";

function TraceRoutePage() {
  const { claimId } = Route.useParams();
  return <TracePage claimId={claimId} />;
}

export const Route = createFileRoute("/claims/$claimId/trace")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: TraceRoutePage,
});
