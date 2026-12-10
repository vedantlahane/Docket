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

export interface FastLaneApproveDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  count: number;
  totalAmount: number;
  isPending: boolean;
  errorMessage?: string;
  onConfirm: () => Promise<void>;
}

export function FastLaneApproveDialog({
  open,
  onOpenChange,
  count,
  totalAmount,
  isPending,
  errorMessage,
  onConfirm,
}: FastLaneApproveDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Approve {count} compliant claims</DialogTitle>
          <DialogDescription>
            Total amount:{" "}
            <span className="font-mono tabular-nums text-ink">
              {formatAmount(totalAmount, "INR")}
            </span>
            . All {count} claims passed deterministic validation, duplicate, and policy checks.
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
