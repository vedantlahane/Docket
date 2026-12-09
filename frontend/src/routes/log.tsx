import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { z } from "zod";
import { hasAnyRole, useAuthStore } from "@/lib/auth";
import { RoleGate, requireAuthenticated } from "@/lib/route-guards";
import { Empty, PageTitle, Tabs, TabsContent, TabsList, TabsTrigger } from "@/ui";

const logSearchSchema = z.object({
  tab: z.enum(["audit", "ops"]).optional(),
});

function LogShellPage() {
  const navigate = useNavigate();
  const { tab } = Route.useSearch();
  const user = useAuthStore((state) => state.user);
  const isAdmin = hasAnyRole(user, ["admin"]);
  const activeTab = isAdmin ? (tab ?? "audit") : "audit";

  return (
    <RoleGate allowedRoles={["reviewer", "admin"]}>
      <section className="space-y-12">
        <PageTitle
          title="What happened, and who decided?"
          subtitle="Append-only audit trail and worker operations."
        />
        <Tabs
          value={activeTab}
          onValueChange={(nextTab) => {
            if (nextTab === "audit" || (nextTab === "ops" && isAdmin)) {
              void navigate({ to: "/log", search: { tab: nextTab } });
            }
          }}
        >
          <TabsList>
            <TabsTrigger value="audit">Audit</TabsTrigger>
            {isAdmin ? <TabsTrigger value="ops">Ops</TabsTrigger> : null}
          </TabsList>
          <TabsContent value="audit">
            <Empty
              message="Audit table connects in Milestone 5."
              detail="Virtualized audit ledger, hash chain verification, and CSV export arrive in M5."
            />
          </TabsContent>
          {isAdmin ? (
            <TabsContent value="ops">
              <Empty
                message="Ops console connects in Milestone 5."
                detail="Run metrics, failed jobs retry, and failure simulation switch arrive in M5."
              />
            </TabsContent>
          ) : null}
        </Tabs>
      </section>
    </RoleGate>
  );
}

export const Route = createFileRoute("/log")({
  validateSearch: (search: Record<string, unknown>) => logSearchSchema.parse(search),
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: LogShellPage,
});
