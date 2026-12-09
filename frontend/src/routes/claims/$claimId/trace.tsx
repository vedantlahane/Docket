import { createFileRoute, Link } from "@tanstack/react-router";
import { requireAuthenticated } from "@/lib/route-guards";
import { Empty, PageTitle, TextLink } from "@/ui";

function TraceShellPage() {
  const { claimId } = Route.useParams();

  return (
    <section className="space-y-12">
      <TextLink asChild arrow="left">
        <Link to="/claims/$claimId" params={{ claimId }}>
          Back to claim
        </Link>
      </TextLink>
      <PageTitle title="Trace" subtitle={`Parallel LangGraph spans for ${claimId}`} isMock />
      <Empty
        message="Workflow trace connects in Milestone 4."
        detail="Parallel agent timeline, tools, tokens, retries, and sanitized payloads arrive in M4."
      />
    </section>
  );
}

export const Route = createFileRoute("/claims/$claimId/trace")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: TraceShellPage,
});
