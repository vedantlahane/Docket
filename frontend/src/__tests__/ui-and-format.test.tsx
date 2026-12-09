import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore } from "@/lib/auth";
import { formatAmount, formatConfidence, formatShortDate, formatTimestamp } from "@/lib/format";
import { useThemeStore } from "@/lib/theme";
import { Amount, Button, Dot, Empty, ErrorState, MockMarker } from "@/ui";

describe("format helpers", () => {
  it("formats INR values with en-IN grouping and dates/confidence", () => {
    expect(formatAmount(124500, "INR")).toBe("₹1,24,500");
    expect(formatAmount(null, "INR")).toBe("—");
    expect(formatConfidence(0.84)).toBe("84%");
    expect(formatShortDate("2026-12-10")).toBe("10 Dec 2026");
    expect(formatTimestamp("2026-12-10T01:20:00Z", { includeZone: true })).toContain("2026-12-10");
  });
});

describe("Theme and auth stores", () => {
  beforeEach(() => {
    window.localStorage.clear();
    useAuthStore.getState().clearSession();
    useThemeStore.getState().setTheme("system");
  });

  it("updates document theme attribute on theme toggle", () => {
    useThemeStore.getState().setTheme("dark");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(window.localStorage.getItem("docket.theme")).toBe("dark");
  });

  it("keeps auth token strictly in memory and not localStorage", () => {
    window.localStorage.clear();
    useAuthStore.getState().setSession(
      {
        id: "u-1",
        email: "reviewer@docket.local",
        fullName: "Rohan Kapoor",
        role: "reviewer",
      },
      "secret-jwt-token",
    );
    expect(useAuthStore.getState().accessToken).toBe("secret-jwt-token");
    expect(window.localStorage.length).toBe(0);
  });
});

describe("UI Kit primitives", () => {
  it("renders Button loading and disabled states", () => {
    render(
      <Button loading variant="primary">
        Save
      </Button>,
    );
    const btn = screen.getByRole("button", { name: /save/i });
    expect(btn).toBeDisabled();
    expect(btn).toHaveAttribute("aria-busy", "true");
  });

  it("renders Dot with mandatory text label", () => {
    render(<Dot tone="high" label="High" />);
    expect(screen.getByText("High")).toBeInTheDocument();
  });

  it("renders Amount empty and error states", () => {
    const { rerender } = render(<Amount value={null} />);
    expect(screen.getByText("—")).toBeInTheDocument();
    rerender(<Amount value={null} error />);
    expect(screen.getByText("Unavailable")).toBeInTheDocument();
  });

  it("renders ErrorState with request id and retry button", () => {
    const onRetry = vi.fn();
    render(<ErrorState message="Load failed." requestId="req_123" onRetry={onRetry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Load failed.");
    expect(screen.getByText("request_id: req_123")).toBeInTheDocument();
    screen.getByRole("button", { name: "Try again" }).click();
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("renders Empty and MockMarker", () => {
    render(
      <div>
        <Empty message="Nothing waiting." />
        <MockMarker isMock />
      </div>,
    );
    expect(screen.getByText("Nothing waiting.")).toBeInTheDocument();
    expect(screen.getByText("mock")).toBeInTheDocument();
  });
});
