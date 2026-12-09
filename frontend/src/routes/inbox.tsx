import { createFileRoute } from "@tanstack/react-router";
import { RoleGate, requireAuthenticated } from "@/lib/route-guards";
import { Empty, PageTitle } from "@/ui";

function InboxShellPage() {
  return (
    <RoleGate allowedRoles={["employee"]}>
      <section className="space-y-12">
        <PageTitle
          title="What's changed?"
          subtitle="Claim status updates and reviewer clarification requests."
        />
        <Empty
          message="Inbox connects in Milestone 6."
          detail="Notification feed and clarification replies arrive in M6."
        />
      </section>
    </RoleGate>
  );
}

export const Route = createFileRoute("/inbox")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: InboxShellPage,
});
