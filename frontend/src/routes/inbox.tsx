import { createFileRoute } from "@tanstack/react-router";
import { InboxPage } from "@/features/inbox/InboxPage";
import { RoleGate, requireAuthenticated } from "@/lib/route-guards";

function InboxRoutePage() {
  return (
    <RoleGate allowedRoles={["employee", "reviewer", "admin"]}>
      <InboxPage />
    </RoleGate>
  );
}

export const Route = createFileRoute("/inbox")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: InboxRoutePage,
});
