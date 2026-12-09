import type { Meta, StoryObj } from "@storybook/react-vite";
import { TextLink } from "@/ui/TextLink";

const meta: Meta<typeof TextLink> = {
  title: "UI/TextLink",
  component: TextLink,
};

export default meta;
type Story = StoryObj<typeof TextLink>;

export const Default: Story = {
  args: {
    href: "#evidence",
    children: "Evidence",
    arrow: "right",
  },
};

export const Active: Story = {
  args: {
    href: "#queue",
    children: "Queue",
    active: true,
  },
};

export const Loading: Story = {
  args: {
    href: "#retry",
    children: "Retrying",
    loading: true,
  },
};

export const Disabled: Story = {
  args: {
    href: "#disabled",
    children: "Unavailable",
    disabled: true,
  },
};

export const Empty: Story = {
  args: {
    href: "#submit",
    children: "Submit a claim",
    arrow: "right",
  },
};

export const ErrorState: Story = {
  render: () => (
    <div className="space-y-2">
      <TextLink href="#retry">Try again</TextLink>
      <p className="text-body text-ink-2">Request timed out.</p>
    </div>
  ),
};
