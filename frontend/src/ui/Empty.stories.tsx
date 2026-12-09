import type { Meta, StoryObj } from "@storybook/react-vite";
import { Empty } from "@/ui/Empty";
import { TextLink } from "@/ui/TextLink";

const meta: Meta<typeof Empty> = {
  title: "UI/Empty",
  component: Empty,
};

export default meta;
type Story = StoryObj<typeof Empty>;

export const Default: Story = {
  args: {
    message: "Nothing waiting.",
    detail: "All claims in this queue have been reviewed.",
    action: (
      <TextLink href="#insights" arrow="right">
        Insights
      </TextLink>
    ),
  },
};
