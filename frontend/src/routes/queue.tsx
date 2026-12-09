import { createFileRoute } from "@tanstack/react-router";
import { z } from "zod";
import { ClaimStatusSchema, RiskLevelSchema } from "@/api/schemas";
import { QueuePage } from "@/features/queue/QueuePage";
import { RoleGate, requireAuthenticated } from "@/lib/route-guards";

const queueSearchSchema = z.object({
  status: ClaimStatusSchema.optional(),
  risk: RiskLevelSchema.optional(),
  cursor: z.string().optional(),
});

function QueueRoutePage() {
  const search = Route.useSearch();
  return (
    <RoleGate allowedRoles={["reviewer", "admin"]}>
      <QueuePage statusFilter={search.status} riskFilter={search.risk} />
    </RoleGate>
  );
}

export const Route = createFileRoute("/queue")({
  validateSearch: (search: Record<string, unknown>) => queueSearchSchema.parse(search),
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: QueueRoutePage,
});
