import type { Meta, StoryObj } from "@storybook/react-vite";
import { Hairline } from "@/ui/Hairline";
import { Kbd } from "@/ui/Kbd";
import { MockMarker } from "@/ui/MockMarker";

const meta: Meta<typeof MockMarker> = {
  title: "UI/MarkersAndDividers",
  component: MockMarker,
};

export default meta;
type Story = StoryObj<typeof MockMarker>;

export const MockBadge: Story = {
  render: () => (
    <div className="space-y-4">
      <div className="flex items-baseline gap-2">
        <span className="text-lead">Workflow trace</span>
        <MockMarker isMock />
      </div>
      <Hairline />
      <div className="flex items-center gap-2 text-body text-ink-2">
        <span>Open command palette</span>
        <Kbd>Ctrl+K</Kbd>
      </div>
    </div>
  ),
};
