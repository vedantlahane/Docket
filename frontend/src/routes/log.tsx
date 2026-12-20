import { createFileRoute } from "@tanstack/react-router";
import { z } from "zod";
import { LogPage } from "@/features/log/LogPage";
import { RoleGate, requireAuthenticated } from "@/lib/route-guards";

const logSearchSchema = z.object({
  tab: z.enum(["audit", "ops", "diagnostics"]).optional(),
  claimId: z.string().optional(),
});

function LogRoutePage() {
  const search = Route.useSearch();
  return (
    <RoleGate allowedRoles={["reviewer", "admin"]}>
      <LogPage tab={search.tab} claimIdFilter={search.claimId} />
    </RoleGate>
  );
}

export const Route = createFileRoute("/log")({
  validateSearch: (search) => logSearchSchema.parse(search),
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: LogRoutePage,
});
