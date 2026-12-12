import { createFileRoute } from "@tanstack/react-router";
import { ClaimsListPage } from "@/features/claims/ClaimsListPage";
import { requireAuthenticated } from "@/lib/route-guards";

function ClaimsRoutePage() {
  return <ClaimsListPage />;
}

export const Route = createFileRoute("/claims/")({
  beforeLoad: ({ location }) => {
    requireAuthenticated(location.pathname);
  },
  component: ClaimsRoutePage,
});
