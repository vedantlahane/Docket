import { createFileRoute } from "@tanstack/react-router";
import { z } from "zod";
import { PoliciesPage } from "@/features/policies/PoliciesPage";
import { RoleGate, requireAuthenticated } from "@/lib/route-guards";

const policiesSearchSchema = z.object({
  asOfDate: z.string().optional(),
  createUser: z.boolean().optional(),
});

function PoliciesRoutePage() {
  const search = Route.useSearch();
  return (
    <RoleGate allowedRoles={["admin"]}>
      <PoliciesPage asOfDate={search.asOfDate} openCreateUser={search.createUser} />
    </RoleGate>
  );
}

export const Route = createFileRoute("/policies")({
  validateSearch: (search) => policiesSearchSchema.parse(search),
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: PoliciesRoutePage,
});
