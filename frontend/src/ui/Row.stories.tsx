import type { Meta, StoryObj } from "@storybook/react-vite";
import { Amount } from "@/ui/Amount";
import { Dot } from "@/ui/Dot";
import { Row } from "@/ui/Row";

const meta: Meta<typeof Row> = {
  title: "UI/Row",
  component: Row,
};

export default meta;
type Story = StoryObj<typeof Row>;

export const Default: Story = {
  render: () => (
    <div className="max-w-column border-t border-line">
      <Row interactive className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Dot tone="high" label="High" />
          <span>Taj Skyline Hotels</span>
          <span className="text-ink-2">Over hotel limit</span>
        </div>
        <Amount value={18400} currency="INR" />
      </Row>
      <Row interactive selected className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Dot tone="medium" label="Medium" />
          <span>IndiGo Airlines</span>
          <span className="text-ink-2">Possible duplicate</span>
        </div>
        <Amount value={12450} currency="INR" />
      </Row>
    </div>
  ),
};

export const Loading: Story = {
  args: {
    loading: true,
  },
};

export const Empty: Story = {
  args: {
    empty: true,
  },
};

export const Disabled: Story = {
  args: {
    disabled: true,
    children: "Processed claim",
  },
};
