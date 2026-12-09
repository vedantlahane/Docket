import { createFileRoute } from "@tanstack/react-router";
import { RoleGate, requireAuthenticated } from "@/lib/route-guards";
import { Empty, PageTitle } from "@/ui";

function InsightsShellPage() {
  return (
    <RoleGate allowedRoles={["reviewer", "admin"]}>
      <section className="space-y-12">
        <PageTitle
          title="How is it doing?"
          subtitle="Audited volume, duplicate precision, and human agreement."
          isMock
        />
        <Empty
          message="Insights connects in Milestone 5."
          detail="KPIs, D3 hairline chart, and evaluation runs arrive in M5."
        />
      </section>
    </RoleGate>
  );
}

export const Route = createFileRoute("/insights")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: InsightsShellPage,
});
