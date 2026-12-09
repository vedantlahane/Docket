import type { Meta, StoryObj } from "@storybook/react-vite";
import { ErrorState } from "@/ui/ErrorState";

const meta: Meta<typeof ErrorState> = {
  title: "UI/ErrorState",
  component: ErrorState,
};

export default meta;
type Story = StoryObj<typeof ErrorState>;

export const Default: Story = {
  args: {
    message: "Could not load the review queue.",
    cause: "The server returned 503 Service Unavailable.",
    requestId: "req_9f4b2c1a",
    onRetry: () => {},
  },
};
