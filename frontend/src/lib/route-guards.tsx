import { Link, redirect } from "@tanstack/react-router";
import type * as React from "react";
import { getHomeRouteForRole, hasAnyRole, type UserRole, useAuthStore } from "@/lib/auth";
import { Empty } from "@/ui/Empty";
import { TextLink } from "@/ui/TextLink";

export function requireAuthenticated(pathname: string) {
  const { user } = useAuthStore.getState();
  if (!user) {
    throw redirect({
      to: "/login",
      search: { redirect: pathname },
    });
  }
  return user;
}

export function RoleGate({
  allowedRoles,
  children,
}: {
  allowedRoles: readonly UserRole[];
  children: React.ReactNode;
}) {
  const user = useAuthStore((state) => state.user);

  if (!user) {
    return null;
  }

  if (!hasAnyRole(user, allowedRoles)) {
    const home = getHomeRouteForRole(user.role);
    return (
      <section className="mx-auto max-w-column pt-24 pb-16">
        <Empty
          message="Access restricted."
          detail={`Your role (${user.role}) cannot open this route.`}
          action={
            <TextLink asChild arrow="left">
              <Link to={home}>Return to workspace</Link>
            </TextLink>
          }
        />
      </section>
    );
  }

  return <>{children}</>;
}
