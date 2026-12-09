import type { Meta, StoryObj } from "@storybook/react-vite";
import { Dot } from "@/ui/Dot";

const meta: Meta<typeof Dot> = {
  title: "UI/Dot",
  component: Dot,
};

export default meta;
type Story = StoryObj<typeof Dot>;

export const Default: Story = {
  render: () => (
    <div className="flex flex-wrap gap-8">
      <Dot tone="high" label="High" />
      <Dot tone="medium" label="Medium" />
      <Dot tone="low" label="Low" />
      <Dot tone="neutral" label="Pending" />
    </div>
  ),
};

export const Loading: Story = {
  render: () => (
    <div className="flex flex-wrap gap-8">
      <Dot tone="neutral" state="pulse" label="validation" />
      <Dot tone="neutral" state="empty" label="duplicates" />
      <Dot tone="low" state="solid" label="policy" />
    </div>
  ),
};

export const Empty: Story = {
  args: {
    tone: "neutral",
    state: "empty",
    label: "Not evaluated",
  },
};

export const ErrorState: Story = {
  args: {
    tone: "high",
    label: "Failed",
  },
};
