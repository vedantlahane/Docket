import type { Meta, StoryObj } from "@storybook/react-vite";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  Field,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
  Skeleton,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  Textarea,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  useDelayedLoading,
} from "@/ui";

const meta: Meta = {
  title: "UI/Primitives",
};

export default meta;
type Story = StoryObj;

export const Controls: Story = {
  render: () => {
    const delayed = useDelayedLoading(false, 250);

    return (
      <div className="max-w-column space-y-8">
        <Tabs defaultValue="audit">
          <TabsList>
            <TabsTrigger value="audit">Audit</TabsTrigger>
            <TabsTrigger value="ops">Ops</TabsTrigger>
          </TabsList>
          <TabsContent value="audit">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Time</TableHead>
                  <TableHead>Actor</TableHead>
                  <TableHead>Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow>
                  <TableCell className="font-mono text-meta">2026-12-10 01:20</TableCell>
                  <TableCell>Rohan Kapoor</TableCell>
                  <TableCell>claim.approved</TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </TabsContent>
          <TabsContent value="ops">
            <div className="flex items-center justify-between border-b border-line py-4">
              <div>
                <p className="text-body text-ink">Simulate failure</p>
                <p className="text-body text-ink-2">Affects live runs on the selected agent.</p>
              </div>
              <Switch label="Simulate failure" />
            </div>
          </TabsContent>
        </Tabs>

        <Field id="category-select" label="Category">
          <Select defaultValue="lodging">
            <SelectTrigger id="category-select">
              <SelectValue placeholder="Choose category" />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                <SelectItem value="lodging">Lodging</SelectItem>
                <SelectItem value="meals">Meals</SelectItem>
                <SelectItem value="airfare">Airfare</SelectItem>
              </SelectGroup>
            </SelectContent>
          </Select>
        </Field>

        <div className="flex flex-wrap items-center gap-4">
          <Dialog>
            <DialogTrigger asChild>
              <Button variant="outline">Reject claim</Button>
            </DialogTrigger>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Reject claim</DialogTitle>
                <DialogDescription>
                  This records a final rejection in the append-only audit log after the 5s undo
                  window.
                </DialogDescription>
              </DialogHeader>
              <Field id="reject-reason" label="Reason" required>
                <Textarea id="reject-reason" placeholder="Explain what violates policy." />
              </Field>
              <DialogFooter>
                <Button variant="text">Cancel</Button>
                <Button variant="primary">Confirm reject</Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>

          <Sheet>
            <SheetTrigger asChild>
              <Button variant="text">Open sheet</Button>
            </SheetTrigger>
            <SheetContent>
              <SheetHeader>
                <SheetTitle>Filter queue</SheetTitle>
                <SheetDescription>Filter rows by risk or status.</SheetDescription>
              </SheetHeader>
              <div className="pt-6">
                <SheetClose asChild>
                  <Button variant="outline">Done</Button>
                </SheetClose>
              </div>
            </SheetContent>
          </Sheet>

          <Tooltip>
            <TooltipTrigger asChild>
              <Button variant="text">Shortcut help</Button>
            </TooltipTrigger>
            <TooltipContent>Press ? anywhere</TooltipContent>
          </Tooltip>
        </div>

        {delayed ? <Skeleton className="h-6 w-32" /> : null}
      </div>
    );
  },
};
