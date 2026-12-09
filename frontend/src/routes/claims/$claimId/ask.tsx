import { createFileRoute, Link } from "@tanstack/react-router";
import { requireAuthenticated } from "@/lib/route-guards";
import { Empty, PageTitle, TextLink } from "@/ui";

function AskWhyShellPage() {
  const { claimId } = Route.useParams();

  return (
    <section className="space-y-12">
      <TextLink asChild arrow="left">
        <Link to="/claims/$claimId" params={{ claimId }}>
          Back to claim
        </Link>
      </TextLink>
      <PageTitle title="Why was this flagged?" subtitle={`Policy chat for ${claimId}`} isMock />
      <Empty
        message="Policy chat connects in Milestone 6."
        detail="Cited conversation memory and streaming answers arrive in M6."
      />
    </section>
  );
}

export const Route = createFileRoute("/claims/$claimId/ask")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: AskWhyShellPage,
});
