import { createFileRoute } from "@tanstack/react-router";
import { DocumentPage } from "@/features/document/DocumentPage";
import { requireAuthenticated } from "@/lib/route-guards";

function DocumentRoutePage() {
  const { claimId } = Route.useParams();
  return <DocumentPage claimId={claimId} />;
}

export const Route = createFileRoute("/claims/$claimId/document")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: DocumentRoutePage,
});
