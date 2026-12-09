import type { Meta, StoryObj } from "@storybook/react-vite";
import { Button } from "@/ui/Button";

const meta: Meta<typeof Button> = {
  title: "UI/Button",
  component: Button,
};

export default meta;
type Story = StoryObj<typeof Button>;

export const Default: Story = {
  args: {
    children: "Approve",
    variant: "primary",
  },
};

export const Variants: Story = {
  render: () => (
    <div className="flex flex-wrap items-center gap-4">
      <Button variant="primary">Approve</Button>
      <Button variant="outline">Escalate</Button>
      <Button variant="text">Ask for clarification</Button>
    </div>
  ),
};

export const Loading: Story = {
  args: {
    children: "Saving",
    loading: true,
  },
};

export const Disabled: Story = {
  args: {
    children: "Approve",
    disabled: true,
  },
};

export const Empty: Story = {
  args: {
    children: "Nothing to submit",
    variant: "outline",
    disabled: true,
  },
};

export const ErrorState: Story = {
  render: () => (
    <div className="space-y-2">
      <Button variant="outline">Try again</Button>
      <p role="alert" className="text-body text-ink-2">
        Could not record decision. Check connection and try again.
      </p>
    </div>
  ),
};
