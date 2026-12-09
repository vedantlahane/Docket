import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { useAuthStore } from "@/lib/auth";
import { routeTree } from "@/routeTree.gen";
import { TooltipProvider } from "@/ui";

async function renderAtPath(initialPath: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createRouter({
    routeTree,
    context: { queryClient },
    history: createMemoryHistory({ initialEntries: [initialPath] }),
  });
  await router.load();

  return render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

describe("Router role gating and shell navigation", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
  });

  it("redirects unauthenticated visits on /queue to /login", async () => {
    await renderAtPath("/queue");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    });
  });

  it("shows employee navigation and blocks /policies with Access restricted", async () => {
    useAuthStore.getState().setSession(
      {
        id: "emp-1",
        email: "emp@docket.local",
        fullName: "Ananya Mehta",
        role: "employee",
      },
      null,
    );
    useAuthStore.getState().setUnreadInboxCount(2);

    await renderAtPath("/policies");

    await waitFor(() => {
      expect(screen.getByText("Access restricted.")).toBeInTheDocument();
    });
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(nav).toHaveTextContent("Submit");
    expect(nav).toHaveTextContent("Inbox(2)");
    expect(nav).not.toHaveTextContent("Queue");
    expect(nav).not.toHaveTextContent("Policies");
  });

  it("opens command palette with Ctrl+K and shortcuts sheet with ?", async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession(
      {
        id: "rev-1",
        email: "rev@docket.local",
        fullName: "Rohan Kapoor",
        role: "reviewer",
      },
      null,
    );

    await renderAtPath("/queue");

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "What's waiting for me?" })).toBeInTheDocument();
    });

    await user.keyboard("{Control>}k{/Control}");
    await waitFor(() => {
      expect(
        screen.getByPlaceholderText("Jump to a page, claim, or action..."),
      ).toBeInTheDocument();
    });

    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(
        screen.queryByPlaceholderText("Jump to a page, claim, or action..."),
      ).not.toBeInTheDocument();
    });

    await user.keyboard("?");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Keyboard shortcuts" })).toBeInTheDocument();
    });
  });
});
