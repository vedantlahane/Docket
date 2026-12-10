import type { ClaimStatus, RiskLevel } from "@/api/schemas";
import { Button } from "@/ui/Button";
import { Field } from "@/ui/Field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/ui/Select";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/ui/Sheet";

export interface QueueFilterSheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  statusFilter?: ClaimStatus;
  riskFilter?: RiskLevel;
  onUpdateFilters: (next: { status?: ClaimStatus; risk?: RiskLevel }) => void;
}

export function QueueFilterSheet({
  open,
  onOpenChange,
  statusFilter,
  riskFilter,
  onUpdateFilters,
}: QueueFilterSheetProps) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent>
        <SheetHeader>
          <SheetTitle>Filter queue</SheetTitle>
          <SheetDescription>Filters persist in the page URL.</SheetDescription>
        </SheetHeader>
        <div className="space-y-6 pt-6">
          <Field id="queue-status-filter" label="Status">
            <Select
              value={statusFilter ?? "all"}
              onValueChange={(val) =>
                onUpdateFilters({
                  status: val === "all" ? undefined : (val as ClaimStatus),
                  risk: riskFilter,
                })
              }
            >
              <SelectTrigger id="queue-status-filter">
                <SelectValue placeholder="All waiting statuses" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All waiting statuses</SelectItem>
                <SelectItem value="escalated">Escalated</SelectItem>
                <SelectItem value="non_compliant">Non-compliant</SelectItem>
                <SelectItem value="needs_information">Needs information</SelectItem>
                <SelectItem value="needs_manual_correction">Needs manual correction</SelectItem>
                <SelectItem value="compliant">Compliant</SelectItem>
              </SelectContent>
            </Select>
          </Field>

          <Field id="queue-risk-filter" label="Risk">
            <Select
              value={riskFilter ?? "all"}
              onValueChange={(val) =>
                onUpdateFilters({
                  status: statusFilter,
                  risk: val === "all" ? undefined : (val as RiskLevel),
                })
              }
            >
              <SelectTrigger id="queue-risk-filter">
                <SelectValue placeholder="All risk levels" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All risk levels</SelectItem>
                <SelectItem value="critical">Critical</SelectItem>
                <SelectItem value="high">High</SelectItem>
                <SelectItem value="medium">Medium</SelectItem>
                <SelectItem value="low">Low</SelectItem>
              </SelectContent>
            </Select>
          </Field>

          <div className="flex items-center gap-4 pt-4">
            <Button
              variant="outline"
              onClick={() => {
                onUpdateFilters({});
                onOpenChange(false);
              }}
            >
              Clear filters
            </Button>
            <Button variant="primary" onClick={() => onOpenChange(false)}>
              Done
            </Button>
          </div>
        </div>
      </SheetContent>
    </Sheet>
  );
}
