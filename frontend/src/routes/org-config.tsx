import { createFileRoute } from "@tanstack/react-router";
import { OrgConfigPage } from "@/features/org-config/OrgConfigPage";
import { RoleGate, requireAuthenticated } from "@/lib/route-guards";

function OrgConfigRoutePage() {
  return (
    <RoleGate allowedRoles={["admin"]}>
      <OrgConfigPage />
    </RoleGate>
  );
}

export const Route = createFileRoute("/org-config")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: OrgConfigRoutePage,
});
