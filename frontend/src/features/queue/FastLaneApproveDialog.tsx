import { formatAmount } from "@/lib/format";
import { Button } from "@/ui/Button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/ui/Dialog";

export interface CurrencyTotal {
  currency: string;
  amount: number;
}

export interface FastLaneApproveDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  count: number;
  totalAmount: number;
  currencyBreakdown?: CurrencyTotal[];
  isPending: boolean;
  errorMessage?: string;
  onConfirm: () => Promise<void>;
}

export function FastLaneApproveDialog({
  open,
  onOpenChange,
  count,
  totalAmount,
  currencyBreakdown,
  isPending,
  errorMessage,
  onConfirm,
}: FastLaneApproveDialogProps) {
  const formattedTotal =
    currencyBreakdown && currencyBreakdown.length > 0
      ? currencyBreakdown.map((entry) => formatAmount(entry.amount, entry.currency)).join(" · ")
      : formatAmount(totalAmount, "INR");

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Approve {count} compliant claims</DialogTitle>
          <DialogDescription>
            Total amount: <span className="font-mono tabular-nums text-ink">{formattedTotal}</span>.
            All {count} claims passed deterministic validation, duplicate, and policy checks.
          </DialogDescription>
        </DialogHeader>
        {errorMessage ? (
          <p role="alert" className="text-body text-ink">
            {errorMessage}
          </p>
        ) : null}
        <DialogFooter>
          <Button variant="text" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant="primary" loading={isPending} onClick={() => void onConfirm()}>
            Approve all {count}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
