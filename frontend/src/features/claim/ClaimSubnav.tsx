import { Link } from "@tanstack/react-router";
import { cn } from "@/lib/cn";

export type ClaimSection = "overview" | "evidence" | "document" | "fix-fields" | "trace" | "ask";

export interface ClaimSubnavProps {
  claimId: string;
  active: ClaimSection;
  showFixFields?: boolean;
}

export function ClaimSubnav({ claimId, active, showFixFields = false }: ClaimSubnavProps) {
  const itemClass = (key: ClaimSection) =>
    cn(
      "inline-flex min-h-11 items-center border-b-2 px-1 text-body transition-colors duration-150 ease-out focus-visible:outline-2 focus-visible:outline-ink focus-visible:outline-offset-2",
      active === key
        ? "border-ink font-semibold text-ink"
        : "border-transparent text-ink-2 hover:text-ink",
    );

  return (
    <nav
      aria-label="Claim inspection"
      className="flex flex-wrap items-center gap-x-6 gap-y-1 border-b border-line"
    >
      <Link to="/claims/$claimId" params={{ claimId }} className={itemClass("overview")}>
        Overview
      </Link>
      <Link to="/claims/$claimId/evidence" params={{ claimId }} className={itemClass("evidence")}>
        Evidence
      </Link>
      <Link to="/claims/$claimId/document" params={{ claimId }} className={itemClass("document")}>
        Document
      </Link>
      {showFixFields || active === "fix-fields" ? (
        <Link
          to="/claims/$claimId/fix-fields"
          params={{ claimId }}
          className={itemClass("fix-fields")}
        >
          Fix fields
        </Link>
      ) : null}
      <Link to="/claims/$claimId/trace" params={{ claimId }} className={itemClass("trace")}>
        Trace
      </Link>
      <Link to="/claims/$claimId/ask" params={{ claimId }} className={itemClass("ask")}>
        Ask why
      </Link>
    </nav>
  );
}
