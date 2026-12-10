import { useNavigate } from "@tanstack/react-router";
import { AuditTab } from "@/features/log/AuditTab";
import { OpsTab } from "@/features/log/OpsTab";
import { hasAnyRole, useAuthStore } from "@/lib/auth";
import { PageTitle, Tabs, TabsContent, TabsList, TabsTrigger } from "@/ui";

export interface LogPageProps {
  tab?: "audit" | "ops";
  claimIdFilter?: string;
}

export function LogPage({ tab, claimIdFilter }: LogPageProps) {
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const isAdmin = hasAnyRole(user, ["admin"]);
  const activeTab = isAdmin ? (tab ?? "audit") : "audit";

  const handleTabChange = (nextTab: string) => {
    if (nextTab === "audit" || (nextTab === "ops" && isAdmin)) {
      void navigate({
        to: "/log",
        search: {
          tab: nextTab,
          claimId: claimIdFilter,
        },
      });
    }
  };

  const handleClaimFilterChange = (nextClaimId?: string) => {
    void navigate({
      to: "/log",
      search: {
        tab: activeTab,
        claimId: nextClaimId,
      },
    });
  };

  return (
    <section className="space-y-12">
      <PageTitle
        title="What happened, and who decided?"
        subtitle="Append-only audit trail and worker operations."
        mockFeature="audit_events"
      />

      <Tabs value={activeTab} onValueChange={handleTabChange}>
        <TabsList>
          <TabsTrigger value="audit">Audit</TabsTrigger>
          {isAdmin ? <TabsTrigger value="ops">Ops</TabsTrigger> : null}
        </TabsList>

        <TabsContent value="audit" className="pt-4">
          <AuditTab claimIdFilter={claimIdFilter} onClaimIdFilterChange={handleClaimFilterChange} />
        </TabsContent>

        {isAdmin ? (
          <TabsContent value="ops" className="pt-4">
            <OpsTab />
          </TabsContent>
        ) : null}
      </Tabs>
    </section>
  );
}
