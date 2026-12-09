import type { Meta, StoryObj } from "@storybook/react-vite";
import { Field } from "@/ui/Field";
import { Input } from "@/ui/Input";

const meta: Meta<typeof Field> = {
  title: "UI/Field",
  component: Field,
};

export default meta;
type Story = StoryObj<typeof Field>;

export const Default: Story = {
  render: () => (
    <Field id="vendor" label="Vendor" hint="As printed on the tax invoice" required>
      <Input id="vendor" defaultValue="Taj Skyline Hotels" />
    </Field>
  ),
};

export const Loading: Story = {
  render: () => (
    <Field id="vendor-loading" label="Vendor" loading>
      <Input id="vendor-loading" />
    </Field>
  ),
};

export const Empty: Story = {
  render: () => (
    <Field id="vendor-empty" label="Vendor" empty>
      <Input id="vendor-empty" />
    </Field>
  ),
};

export const Disabled: Story = {
  render: () => (
    <Field id="vendor-disabled" label="Vendor" disabled>
      <Input id="vendor-disabled" disabled defaultValue="Taj Skyline Hotels" />
    </Field>
  ),
};

export const ErrorState: Story = {
  render: () => (
    <Field id="vendor-error" label="Vendor" error="Vendor name is required.">
      <Input id="vendor-error" hasError />
    </Field>
  ),
};
