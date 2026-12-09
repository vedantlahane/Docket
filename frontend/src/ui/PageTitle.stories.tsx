import type { Meta, StoryObj } from "@storybook/react-vite";
import { PageTitle } from "@/ui/PageTitle";

const meta: Meta<typeof PageTitle> = {
  title: "UI/PageTitle",
  component: PageTitle,
};

export default meta;
type Story = StoryObj<typeof PageTitle>;

export const Default: Story = {
  args: {
    heroNumber: 14,
    heroLabel: "waiting",
    title: "What's waiting for me?",
    subtitle: "Sorted by risk, then age.",
  },
};

export const WithMockBadge: Story = {
  args: {
    title: "How is it doing?",
    subtitle: "Last 30 days across all audited claims.",
    isMock: true,
  },
};

export const Loading: Story = {
  args: {
    heroNumber: 0,
    title: "Loading",
    subtitle: "Loading",
    loading: true,
  },
};
