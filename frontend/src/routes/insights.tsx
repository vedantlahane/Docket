import { createFileRoute } from "@tanstack/react-router";
import { InsightsPage } from "@/features/insights/InsightsPage";
import { RoleGate, requireAuthenticated } from "@/lib/route-guards";

function InsightsRoutePage() {
  return (
    <RoleGate allowedRoles={["reviewer", "admin"]}>
      <InsightsPage />
    </RoleGate>
  );
}

export const Route = createFileRoute("/insights")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: InsightsRoutePage,
});
