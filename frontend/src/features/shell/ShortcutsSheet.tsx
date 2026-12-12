import { hasAnyRole, type UserRole, useAuthStore } from "@/lib/auth";
import { useUiStore } from "@/lib/ui-store";
import { Kbd, Row, Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/ui";

interface ShortcutItem {
  keys: string[];
  label: string;
  roles?: readonly UserRole[];
}

const SHORTCUT_GROUPS: ReadonlyArray<{ heading: string; items: readonly ShortcutItem[] }> = [
  {
    heading: "Claim review",
    items: [
      { keys: ["A"], label: "Approve claim", roles: ["reviewer", "admin"] },
      { keys: ["R"], label: "Reject claim", roles: ["reviewer", "admin"] },
      { keys: ["E"], label: "Escalate claim", roles: ["reviewer", "admin"] },
      { keys: ["C"], label: "Ask for clarification", roles: ["reviewer", "admin"] },
    ],
  },
  {
    heading: "Queue navigation",
    items: [
      { keys: ["J", "K"], label: "Next / previous row", roles: ["reviewer", "admin"] },
      { keys: ["Enter"], label: "Open selected row", roles: ["reviewer", "admin"] },
      { keys: ["Esc"], label: "Back or close panel" },
    ],
  },
  {
    heading: "Go to",
    items: [
      { keys: ["G", "Q"], label: "Go to Queue", roles: ["reviewer", "admin"] },
      { keys: ["G", "C"], label: "Go to Claims" },
      { keys: ["G", "S"], label: "Go to Submit" },
      { keys: ["G", "B"], label: "Go to Inbox" },
      { keys: ["G", "I"], label: "Go to Insights", roles: ["reviewer", "admin"] },
      { keys: ["G", "L"], label: "Go to Log", roles: ["reviewer", "admin"] },
      { keys: ["G", "P"], label: "Go to Policies", roles: ["admin"] },
    ],
  },
  {
    heading: "General",
    items: [
      { keys: ["Ctrl/Cmd+K"], label: "Open command palette" },
      { keys: ["?"], label: "Toggle keyboard shortcuts" },
    ],
  },
];

export function ShortcutsSheet() {
  const open = useUiStore((state) => state.shortcutsOpen);
  const setOpen = useUiStore((state) => state.setShortcutsOpen);
  const user = useAuthStore((state) => state.user);

  const visibleGroups = SHORTCUT_GROUPS.map((group) => ({
    heading: group.heading,
    items: group.items.filter((item) => !item.roles || hasAnyRole(user, item.roles)),
  })).filter((group) => group.items.length > 0);

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetContent>
        <SheetHeader>
          <SheetTitle>Keyboard shortcuts</SheetTitle>
          <SheetDescription>Disabled while typing inside an input or text area.</SheetDescription>
        </SheetHeader>
        <div className="space-y-6 pt-4">
          {visibleGroups.map((group) => (
            <div key={group.heading} className="space-y-1">
              <p className="font-mono text-meta uppercase tracking-wider text-ink-2">
                {group.heading}
              </p>
              {group.items.map((shortcut) => (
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
          ))}
        </div>
      </SheetContent>
    </Sheet>
  );
}
