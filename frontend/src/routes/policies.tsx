import { createFileRoute } from "@tanstack/react-router";
import { RoleGate, requireAuthenticated } from "@/lib/route-guards";
import { Empty, PageTitle } from "@/ui";

function PoliciesShellPage() {
  return (
    <RoleGate allowedRoles={["admin"]}>
      <section className="space-y-12">
        <PageTitle
          title="What does the system believe?"
          subtitle="Versioned policy documents, FAISS ingestion, and verified rules."
        />
        <Empty
          message="Policies workspace connects in Milestone 6."
          detail="Policy upload, ingestion status polling, and rule verification arrive in M6."
        />
      </section>
    </RoleGate>
  );
}

export const Route = createFileRoute("/policies")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: PoliciesShellPage,
});
