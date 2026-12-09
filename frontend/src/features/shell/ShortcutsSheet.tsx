import { useUiStore } from "@/lib/ui-store";
import { Kbd, Row, Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/ui";

const SHORTCUTS: ReadonlyArray<{ keys: string[]; label: string }> = [
  { keys: ["A"], label: "Approve claim" },
  { keys: ["R"], label: "Reject claim" },
  { keys: ["E"], label: "Escalate claim" },
  { keys: ["C"], label: "Ask for clarification" },
  { keys: ["J", "K"], label: "Next / previous row" },
  { keys: ["Enter"], label: "Open selected row" },
  { keys: ["Esc"], label: "Back or close panel" },
  { keys: ["G", "Q"], label: "Go to Queue" },
  { keys: ["G", "I"], label: "Go to Insights" },
  { keys: ["G", "L"], label: "Go to Log" },
  { keys: ["Ctrl/Cmd+K"], label: "Open command palette" },
  { keys: ["?"], label: "Toggle keyboard shortcuts" },
];

export function ShortcutsSheet() {
  const open = useUiStore((state) => state.shortcutsOpen);
  const setOpen = useUiStore((state) => state.setShortcutsOpen);

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetContent>
        <SheetHeader>
          <SheetTitle>Keyboard shortcuts</SheetTitle>
          <SheetDescription>Disabled while typing inside an input or text area.</SheetDescription>
        </SheetHeader>
        <div className="pt-4">
          {SHORTCUTS.map((shortcut) => (
            <Row key={shortcut.label} className="flex items-center justify-between gap-4">
              <span className="text-body text-ink">{shortcut.label}</span>
              <span className="flex items-center gap-1">
                {shortcut.keys.map((key) => (
                  <Kbd key={key}>{key}</Kbd>
                ))}
              </span>
            </Row>
          ))}
        </div>
      </SheetContent>
    </Sheet>
  );
}
