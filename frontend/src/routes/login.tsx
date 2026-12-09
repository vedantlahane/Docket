import { createFileRoute } from "@tanstack/react-router";
import { z } from "zod";
import { LoginPage } from "@/features/auth/LoginPage";

const loginSearchSchema = z.object({
  redirect: z.string().optional(),
});

function LoginRoutePage() {
  const search = Route.useSearch();
  return <LoginPage redirectTo={search.redirect} />;
}

export const Route = createFileRoute("/login")({
  validateSearch: (search: Record<string, unknown>) => loginSearchSchema.parse(search),
  component: LoginRoutePage,
});
