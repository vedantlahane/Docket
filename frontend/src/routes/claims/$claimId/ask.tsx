import { createFileRoute } from "@tanstack/react-router";
import { AskWhyPage } from "@/features/chat/AskWhyPage";
import { requireAuthenticated } from "@/lib/route-guards";

function AskWhyRoutePage() {
  const { claimId } = Route.useParams();
  return <AskWhyPage claimId={claimId} />;
}

export const Route = createFileRoute("/claims/$claimId/ask")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: AskWhyRoutePage,
});
