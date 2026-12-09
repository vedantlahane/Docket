import type { Meta, StoryObj } from "@storybook/react-vite";
import { Amount } from "@/ui/Amount";

const meta: Meta<typeof Amount> = {
  title: "UI/Amount",
  component: Amount,
};

export default meta;
type Story = StoryObj<typeof Amount>;

export const Default: Story = {
  args: {
    value: 124500,
    currency: "INR",
    size: "value",
  },
};

export const Loading: Story = {
  args: {
    value: null,
    loading: true,
  },
};

export const Empty: Story = {
  args: {
    value: null,
  },
};

export const ErrorState: Story = {
  args: {
    value: null,
    error: true,
  },
};
