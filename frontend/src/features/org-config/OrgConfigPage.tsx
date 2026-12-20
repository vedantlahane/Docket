import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { orgConfigApi, type ResolvedContractDto } from "@/api/orgConfig";
import { ProposalsTab } from "@/features/org-config/ProposalsTab";
import {
  Button,
  Empty,
  ErrorState,
  Field,
  Hairline,
  Input,
  PageTitle,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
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
} from "@/ui";

const ARCHETYPES = [
  "lodging",
  "meals",
  "travel",
  "airfare",
  "ground_transport",
  "telecom",
  "office_supplies",
  "software",
  "training",
  "client_entertainment",
  "allowance",
  "generic",
] as const;

const TAX_REGIMES = ["india_gst", "us_sales_tax", "eu_vat", "none"] as const;
const FIELD_KINDS = ["field", "declaration", "attachment"] as const;
const FIELD_TYPES = [
  "text",
  "textarea",
  "number",
  "money",
  "date",
  "boolean",
  "select",
  "lookup",
  "user_search",
  "gstin",
  "file",
] as const;
const WIDGET_HINTS = [
  "input",
  "textarea",
  "number",
  "currency",
  "date_picker",
  "dropdown",
  "select_cards",
  "checkbox",
  "lookup_search",
  "directory_search",
  "file_dropzone",
] as const;

function parseOptionalJson(raw: string): Record<string, unknown> | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const parsed = JSON.parse(trimmed) as unknown;
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error("Predicate must be a JSON object.");
  }
  return parsed as Record<string, unknown>;
}

export function OrgConfigPage() {
  const qc = useQueryClient();

  const orgQuery = useQuery({ queryKey: ["org", "profile"], queryFn: orgConfigApi.getOrg });
  const catsQuery = useQuery({
    queryKey: ["org", "categories"],
    queryFn: orgConfigApi.listCategories,
  });
  const fieldsQuery = useQuery({ queryKey: ["org", "fields"], queryFn: orgConfigApi.listFields });
  const masterQuery = useQuery({
    queryKey: ["org", "master-data"],
    queryFn: orgConfigApi.listMasterData,
  });
  const approvalsQuery = useQuery({
    queryKey: ["org", "approval-policies"],
    queryFn: orgConfigApi.listApprovalPolicies,
  });
  const versionsQuery = useQuery({
    queryKey: ["org", "versions"],
    queryFn: orgConfigApi.listVersions,
  });

  // Org profile state
  const [orgName, setOrgName] = useState("");
  const [orgCurrency, setOrgCurrency] = useState("INR");
  const [orgCountry, setOrgCountry] = useState("IN");
  const [orgTaxRegime, setOrgTaxRegime] = useState("india_gst");

  // Category creation state
  const [catCode, setCatCode] = useState("");
  const [catLabel, setCatLabel] = useState("");
  const [catArchetype, setCatArchetype] = useState<string>("generic");
  const [catAliases, setCatAliases] = useState("");

  // Field creation state
  const [fldCategory, setFldCategory] = useState("*");
  const [fldKey, setFldKey] = useState("");
  const [fldLabel, setFldLabel] = useState("");
  const [fldKind, setFldKind] = useState<"field" | "declaration" | "attachment">("field");
  const [fldType, setFldType] = useState<string>("text");
  const [fldWidget, setFldWidget] = useState<string>("input");
  const [fldLookup, setFldLookup] = useState("");
  const [fldRequired, setFldRequired] = useState(false);
  const [fldRequiredWhen, setFldRequiredWhen] = useState("");
  const [fldPromptHint, setFldPromptHint] = useState("");

  // Master data state
  const [mdType, setMdType] = useState("cost_center");
  const [mdCode, setMdCode] = useState("");
  const [mdLabel, setMdLabel] = useState("");

  // Approval policy state
  const [apCode, setApCode] = useState("");
  const [apName, setApName] = useState("");
  const [apPriority, setApPriority] = useState("100");
  const [apWhen, setApWhen] = useState("");
  const [apTarget, setApTarget] = useState("manager");

  // Simulator & publish state
  const [simCategory, setSimCategory] = useState("lodging");
  const [simAmount, setSimAmount] = useState("15000");
  const [simCurrency, setSimCurrency] = useState("INR");
  const [simGrade, setSimGrade] = useState("");
  const [simCountry, setSimCountry] = useState("IN");
  const [simResult, setSimResult] = useState<ResolvedContractDto | null>(null);
  const [publishSummary, setPublishSummary] = useState("");

  const updateOrgMut = useMutation({
    mutationFn: orgConfigApi.updateOrg,
    onSuccess: () => {
      toast.success("Organization settings updated.");
      void qc.invalidateQueries({ queryKey: ["org", "profile"] });
    },
    onError: (err) => toast.error(err.message),
  });

  const createCatMut = useMutation({
    mutationFn: orgConfigApi.createCategory,
    onSuccess: () => {
      toast.success("Category created.");
      setCatCode("");
      setCatLabel("");
      setCatAliases("");
      void qc.invalidateQueries({ queryKey: ["org", "categories"] });
    },
    onError: (err) => toast.error(err.message),
  });

  const toggleCatMut = useMutation({
    mutationFn: ({ id, is_active }: { id: string; is_active: boolean }) =>
      orgConfigApi.updateCategory(id, { is_active }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["org", "categories"] }),
    onError: (err) => toast.error(err.message),
  });

  const createFieldMut = useMutation({
    mutationFn: orgConfigApi.createField,
    onSuccess: () => {
      toast.success("Field definition added.");
      setFldKey("");
      setFldLabel("");
      setFldLookup("");
      setFldRequiredWhen("");
      setFldPromptHint("");
      void qc.invalidateQueries({ queryKey: ["org", "fields"] });
    },
    onError: (err) => toast.error(err.message),
  });

  const deleteFieldMut = useMutation({
    mutationFn: orgConfigApi.deleteField,
    onSuccess: () => {
      toast.success("Field removed.");
      void qc.invalidateQueries({ queryKey: ["org", "fields"] });
    },
    onError: (err) => toast.error(err.message),
  });

  const createMdMut = useMutation({
    mutationFn: orgConfigApi.createMasterData,
    onSuccess: () => {
      toast.success("Master data item added.");
      setMdCode("");
      setMdLabel("");
      void qc.invalidateQueries({ queryKey: ["org", "master-data"] });
    },
    onError: (err) => toast.error(err.message),
  });

  const deleteMdMut = useMutation({
    mutationFn: orgConfigApi.deleteMasterData,
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["org", "master-data"] }),
    onError: (err) => toast.error(err.message),
  });

  const createApMut = useMutation({
    mutationFn: orgConfigApi.createApprovalPolicy,
    onSuccess: () => {
      toast.success("Approval policy created.");
      setApCode("");
      setApName("");
      setApWhen("");
      void qc.invalidateQueries({ queryKey: ["org", "approval-policies"] });
    },
    onError: (err) => toast.error(err.message),
  });

  const deleteApMut = useMutation({
    mutationFn: orgConfigApi.deleteApprovalPolicy,
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["org", "approval-policies"] }),
    onError: (err) => toast.error(err.message),
  });

  const publishMut = useMutation({
    mutationFn: (summary: string) => orgConfigApi.publishVersion(summary),
    onSuccess: (ver) => {
      toast.success(`Published configuration v${ver.version}.`);
      setPublishSummary("");
      void qc.invalidateQueries({ queryKey: ["org", "versions"] });
      void qc.invalidateQueries({ queryKey: ["org", "profile"] });
    },
    onError: (err) => toast.error(err.message),
  });

  const simulateMut = useMutation({
    mutationFn: orgConfigApi.resolveContract,
    onSuccess: (res) => setSimResult(res),
    onError: (err) => toast.error(err.message),
  });

  if (orgQuery.isError) {
    return <ErrorState message={orgQuery.error.message} onRetry={() => void orgQuery.refetch()} />;
  }

  const org = orgQuery.data;

  return (
    <section className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <PageTitle title="Organization configuration" />
        {org ? (
          <p className="font-mono text-meta text-ink-2">
            {org.slug} · {org.tax_regime} ·{" "}
            {org.active_config_version
              ? `published v${org.active_config_version}`
              : "no published version"}
          </p>
        ) : null}
      </div>

      <Tabs defaultValue="org" className="space-y-6">
        <TabsList>
          <TabsTrigger value="org">Organization</TabsTrigger>
          <TabsTrigger value="categories">Categories</TabsTrigger>
          <TabsTrigger value="fields">Fields &amp; Declarations</TabsTrigger>
          <TabsTrigger value="master">Master Data</TabsTrigger>
          <TabsTrigger value="approvals">Approval Chains</TabsTrigger>
          <TabsTrigger value="proposals">Proposals</TabsTrigger>
          <TabsTrigger value="simulate">Simulator &amp; Publish</TabsTrigger>
        </TabsList>

        <TabsContent value="org" className="space-y-6">
          <form
            className="grid max-w-2xl gap-4 sm:grid-cols-2"
            onSubmit={(e) => {
              e.preventDefault();
              updateOrgMut.mutate({
                name: orgName || org?.name,
                default_currency: orgCurrency.toUpperCase(),
                country_code: orgCountry.toUpperCase(),
                tax_regime: orgTaxRegime,
              });
            }}
          >
            <Field id="org-name" label="Organization name">
              <Input
                id="org-name"
                value={orgName || org?.name || ""}
                onChange={(e) => setOrgName(e.target.value)}
              />
            </Field>
            <Field id="org-ccy" label="Default currency">
              <Input
                id="org-ccy"
                maxLength={3}
                className="font-mono uppercase"
                value={orgCurrency}
                onChange={(e) => setOrgCurrency(e.target.value.toUpperCase())}
              />
            </Field>
            <Field id="org-country" label="Country code (ISO-2)">
              <Input
                id="org-country"
                maxLength={2}
                className="font-mono uppercase"
                value={orgCountry}
                onChange={(e) => setOrgCountry(e.target.value.toUpperCase())}
              />
            </Field>
            <Field id="org-tax" label="Tax regime">
              <Select value={orgTaxRegime} onValueChange={setOrgTaxRegime}>
                <SelectTrigger id="org-tax">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {TAX_REGIMES.map((r) => (
                    <SelectItem key={r} value={r}>
                      {r}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <div className="sm:col-span-2">
              <Button type="submit" disabled={updateOrgMut.isPending}>
                Save organization settings
              </Button>
            </div>
          </form>
        </TabsContent>

        <TabsContent value="categories" className="space-y-6">
          <form
            className="grid gap-4 border-b border-line pb-6 sm:grid-cols-4 sm:items-end"
            onSubmit={(e) => {
              e.preventDefault();
              if (!catCode.trim() || !catLabel.trim()) return;
              createCatMut.mutate({
                code: catCode.trim(),
                label: catLabel.trim(),
                canonical_archetype: catArchetype,
                aliases_json: catAliases
                  .split(",")
                  .map((s) => s.trim())
                  .filter(Boolean),
              });
            }}
          >
            <Field id="cat-code" label="Code">
              <Input
                id="cat-code"
                placeholder="hotel_stay"
                value={catCode}
                onChange={(e) => setCatCode(e.target.value)}
              />
            </Field>
            <Field id="cat-label" label="Label">
              <Input
                id="cat-label"
                placeholder="Hotel Stay"
                value={catLabel}
                onChange={(e) => setCatLabel(e.target.value)}
              />
            </Field>
            <Field id="cat-arch" label="Archetype">
              <Select value={catArchetype} onValueChange={setCatArchetype}>
                <SelectTrigger id="cat-arch">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {ARCHETYPES.map((a) => (
                    <SelectItem key={a} value={a}>
                      {a}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field id="cat-aliases" label="Aliases (comma-separated)">
              <Input
                id="cat-aliases"
                placeholder="hotel, lodging"
                value={catAliases}
                onChange={(e) => setCatAliases(e.target.value)}
              />
            </Field>
            <div>
              <Button type="submit" disabled={createCatMut.isPending}>
                Add category
              </Button>
            </div>
          </form>

          {(catsQuery.data ?? []).length === 0 ? (
            <Empty
              message="No categories yet"
              detail="Add expense categories for this organization."
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Code</TableHead>
                  <TableHead>Label</TableHead>
                  <TableHead>Archetype</TableHead>
                  <TableHead>Aliases</TableHead>
                  <TableHead>Active</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(catsQuery.data ?? []).map((cat) => (
                  <TableRow key={cat.id}>
                    <TableCell className="font-mono text-meta">{cat.code}</TableCell>
                    <TableCell>{cat.label}</TableCell>
                    <TableCell className="font-mono text-meta">{cat.canonical_archetype}</TableCell>
                    <TableCell className="text-meta text-ink-2">
                      {cat.aliases_json.join(", ") || "—"}
                    </TableCell>
                    <TableCell>
                      <Switch
                        checked={cat.is_active}
                        onCheckedChange={(checked) =>
                          toggleCatMut.mutate({ id: cat.id, is_active: checked })
                        }
                      />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </TabsContent>

        <TabsContent value="fields" className="space-y-6">
          <form
            className="grid gap-4 border-b border-line pb-6 sm:grid-cols-3"
            onSubmit={(e) => {
              e.preventDefault();
              try {
                createFieldMut.mutate({
                  category_code: fldCategory || "*",
                  field_key: fldKey.trim(),
                  label: fldLabel.trim(),
                  kind: fldKind,
                  field_type: fldType,
                  widget_hint: fldWidget,
                  lookup_source: fldLookup.trim() || undefined,
                  is_required: fldRequired,
                  required_when: parseOptionalJson(fldRequiredWhen),
                  prompt_hint: fldPromptHint.trim() || undefined,
                });
              } catch (err) {
                toast.error(err instanceof Error ? err.message : "Invalid predicate JSON.");
              }
            }}
          >
            <Field id="fld-cat" label="Category (* for global)">
              <Input
                id="fld-cat"
                value={fldCategory}
                onChange={(e) => setFldCategory(e.target.value)}
                className="font-mono"
              />
            </Field>
            <Field id="fld-key" label="Field key">
              <Input
                id="fld-key"
                placeholder="charge_code"
                value={fldKey}
                onChange={(e) => setFldKey(e.target.value)}
                className="font-mono"
              />
            </Field>
            <Field id="fld-label" label="Label">
              <Input
                id="fld-label"
                placeholder="Charge Code"
                value={fldLabel}
                onChange={(e) => setFldLabel(e.target.value)}
              />
            </Field>
            <Field id="fld-kind" label="Kind">
              <Select value={fldKind} onValueChange={(v) => setFldKind(v as typeof fldKind)}>
                <SelectTrigger id="fld-kind">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {FIELD_KINDS.map((k) => (
                    <SelectItem key={k} value={k}>
                      {k}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field id="fld-type" label="Type">
              <Select value={fldType} onValueChange={setFldType}>
                <SelectTrigger id="fld-type">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {FIELD_TYPES.map((t) => (
                    <SelectItem key={t} value={t}>
                      {t}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field id="fld-widget" label="Widget hint">
              <Select value={fldWidget} onValueChange={setFldWidget}>
                <SelectTrigger id="fld-widget">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {WIDGET_HINTS.map((w) => (
                    <SelectItem key={w} value={w}>
                      {w}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field id="fld-lookup" label="Lookup source (optional)">
              <Input
                id="fld-lookup"
                placeholder="cost_center"
                value={fldLookup}
                onChange={(e) => setFldLookup(e.target.value)}
                className="font-mono"
              />
            </Field>
            <Field id="fld-hint" label="Conversational prompt hint">
              <Input
                id="fld-hint"
                placeholder="Which project or cost center?"
                value={fldPromptHint}
                onChange={(e) => setFldPromptHint(e.target.value)}
              />
            </Field>
            <div className="flex items-center gap-3 pt-6">
              <Switch id="fld-req" checked={fldRequired} onCheckedChange={setFldRequired} />
              <label htmlFor="fld-req" className="text-body">
                Always required
              </label>
            </div>
            <div className="sm:col-span-3">
              <Field id="fld-cond" label="Conditional required_when predicate (JSON, optional)">
                <Textarea
                  id="fld-cond"
                  rows={2}
                  className="font-mono text-meta"
                  placeholder='{"op":"gt","field":"claim.total_amount","value":50000}'
                  value={fldRequiredWhen}
                  onChange={(e) => setFldRequiredWhen(e.target.value)}
                />
              </Field>
            </div>
            <div className="sm:col-span-3">
              <Button type="submit" disabled={createFieldMut.isPending}>
                Add field / declaration
              </Button>
            </div>
          </form>

          {(fieldsQuery.data ?? []).length === 0 ? (
            <Empty
              message="No custom fields configured"
              detail="This organization currently uses core invoice fields only."
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Scope</TableHead>
                  <TableHead>Key</TableHead>
                  <TableHead>Kind</TableHead>
                  <TableHead>Label</TableHead>
                  <TableHead>Widget</TableHead>
                  <TableHead>Required</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {(fieldsQuery.data ?? []).map((f) => (
                  <TableRow key={f.id}>
                    <TableCell className="font-mono text-meta">{f.category_code}</TableCell>
                    <TableCell className="font-mono text-meta">{f.field_key}</TableCell>
                    <TableCell className="font-mono text-meta">{f.kind}</TableCell>
                    <TableCell>{f.label}</TableCell>
                    <TableCell className="font-mono text-meta">{f.widget_hint}</TableCell>
                    <TableCell className="font-mono text-meta">
                      {f.is_required ? "always" : f.required_when ? "conditional" : "optional"}
                    </TableCell>
                    <TableCell>
                      <Button
                        variant="text"
                        size="compact"
                        onClick={() => deleteFieldMut.mutate(f.id)}
                      >
                        Remove
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </TabsContent>

        <TabsContent value="master" className="space-y-6">
          <form
            className="grid gap-4 border-b border-line pb-6 sm:grid-cols-4 sm:items-end"
            onSubmit={(e) => {
              e.preventDefault();
              if (!mdCode.trim() || !mdLabel.trim()) return;
              createMdMut.mutate({ data_type: mdType, code: mdCode.trim(), label: mdLabel.trim() });
            }}
          >
            <Field id="md-type" label="Data type">
              <Input
                id="md-type"
                value={mdType}
                onChange={(e) => setMdType(e.target.value)}
                className="font-mono"
                placeholder="cost_center"
              />
            </Field>
            <Field id="md-code" label="Code">
              <Input
                id="md-code"
                value={mdCode}
                onChange={(e) => setMdCode(e.target.value)}
                className="font-mono"
                placeholder="CC-1001"
              />
            </Field>
            <Field id="md-label" label="Label">
              <Input
                id="md-label"
                value={mdLabel}
                onChange={(e) => setMdLabel(e.target.value)}
                placeholder="Engineering Ops"
              />
            </Field>
            <Button type="submit" disabled={createMdMut.isPending}>
              Add item
            </Button>
          </form>

          {(masterQuery.data ?? []).length === 0 ? (
            <Empty
              message="No master data items"
              detail="Add cost centers, project codes, city tiers, or employee grades."
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Type</TableHead>
                  <TableHead>Code</TableHead>
                  <TableHead>Label</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {(masterQuery.data ?? []).map((item) => (
                  <TableRow key={item.id}>
                    <TableCell className="font-mono text-meta">{item.data_type}</TableCell>
                    <TableCell className="font-mono text-meta">{item.code}</TableCell>
                    <TableCell>{item.label}</TableCell>
                    <TableCell>
                      <Button
                        variant="text"
                        size="compact"
                        onClick={() => deleteMdMut.mutate(item.id)}
                      >
                        Remove
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </TabsContent>

        <TabsContent value="approvals" className="space-y-6">
          <form
            className="grid gap-4 border-b border-line pb-6 sm:grid-cols-4"
            onSubmit={(e) => {
              e.preventDefault();
              try {
                createApMut.mutate({
                  code: apCode.trim(),
                  name: apName.trim(),
                  priority: Number(apPriority) || 100,
                  when_predicate: parseOptionalJson(apWhen),
                  steps_json: [
                    { step_order: 1, approver_type: "role", target: apTarget.trim() || "reviewer" },
                  ],
                });
              } catch (err) {
                toast.error(err instanceof Error ? err.message : "Invalid predicate JSON.");
              }
            }}
          >
            <Field id="ap-code" label="Code">
              <Input
                id="ap-code"
                placeholder="HIGH_VALUE"
                value={apCode}
                onChange={(e) => setApCode(e.target.value)}
                className="font-mono"
              />
            </Field>
            <Field id="ap-name" label="Name">
              <Input
                id="ap-name"
                placeholder="High Value Approval"
                value={apName}
                onChange={(e) => setApName(e.target.value)}
              />
            </Field>
            <Field id="ap-prio" label="Priority">
              <Input
                id="ap-prio"
                type="number"
                value={apPriority}
                onChange={(e) => setApPriority(e.target.value)}
                className="font-mono"
              />
            </Field>
            <Field id="ap-target" label="Step 1 approver role">
              <Input
                id="ap-target"
                value={apTarget}
                onChange={(e) => setApTarget(e.target.value)}
                className="font-mono"
              />
            </Field>
            <div className="sm:col-span-4">
              <Field id="ap-when" label="When predicate (JSON, optional)">
                <Textarea
                  id="ap-when"
                  rows={2}
                  className="font-mono text-meta"
                  placeholder='{"op":"gte","field":"claim.total_amount","value":50000}'
                  value={apWhen}
                  onChange={(e) => setApWhen(e.target.value)}
                />
              </Field>
            </div>
            <div>
              <Button type="submit" disabled={createApMut.isPending}>
                Add approval policy
              </Button>
            </div>
          </form>

          {(approvalsQuery.data ?? []).length === 0 ? (
            <Empty
              message="No approval policies"
              detail="Docket's default deterministic routing applies until policies are added."
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Priority</TableHead>
                  <TableHead>Code</TableHead>
                  <TableHead>Name</TableHead>
                  <TableHead>Steps</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {(approvalsQuery.data ?? []).map((ap) => (
                  <TableRow key={ap.id}>
                    <TableCell className="font-mono text-meta">{ap.priority}</TableCell>
                    <TableCell className="font-mono text-meta">{ap.code}</TableCell>
                    <TableCell>{ap.name}</TableCell>
                    <TableCell className="font-mono text-meta">
                      {ap.steps_json.map((s) => `${s.step_order}:${s.target}`).join(" → ")}
                    </TableCell>
                    <TableCell>
                      <Button
                        variant="text"
                        size="compact"
                        onClick={() => deleteApMut.mutate(ap.id)}
                      >
                        Remove
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </TabsContent>

        <TabsContent value="simulate" className="space-y-6">
          <form
            className="grid gap-4 sm:grid-cols-6 sm:items-end"
            onSubmit={(e) => {
              e.preventDefault();
              simulateMut.mutate({
                category: simCategory,
                currency: simCurrency.toUpperCase(),
                total_amount: simAmount || "0",
                simulated_employee: {
                  grade: simGrade.trim() || undefined,
                  country_code: simCountry.trim().toUpperCase() || undefined,
                },
              });
            }}
          >
            <Field id="sim-cat" label="Category">
              <Input
                id="sim-cat"
                value={simCategory}
                onChange={(e) => setSimCategory(e.target.value)}
                className="font-mono"
              />
            </Field>
            <Field id="sim-amt" label="Amount">
              <Input
                id="sim-amt"
                value={simAmount}
                onChange={(e) => setSimAmount(e.target.value)}
                className="font-mono"
              />
            </Field>
            <Field id="sim-ccy" label="Currency">
              <Input
                id="sim-ccy"
                maxLength={3}
                value={simCurrency}
                onChange={(e) => setSimCurrency(e.target.value.toUpperCase())}
                className="font-mono uppercase"
              />
            </Field>
            <Field id="sim-grade" label="Sim Grade">
              <Input
                id="sim-grade"
                placeholder="L7"
                value={simGrade}
                onChange={(e) => setSimGrade(e.target.value)}
                className="font-mono"
              />
            </Field>
            <Field id="sim-country" label="Sim Country">
              <Input
                id="sim-country"
                maxLength={2}
                placeholder="IN"
                value={simCountry}
                onChange={(e) => setSimCountry(e.target.value.toUpperCase())}
                className="font-mono uppercase"
              />
            </Field>
            <Button type="submit" disabled={simulateMut.isPending}>
              Preview contract
            </Button>
          </form>

          {simResult ? (
            <div className="space-y-4 border border-line bg-paper-2/40 p-4">
              <p className="font-mono text-meta text-ink-2">
                {simResult.category_label} ({simResult.canonical_archetype}) · ready:{" "}
                {simResult.ready_to_submit ? "yes" : "no"} · missing:{" "}
                {simResult.missing_required_keys.join(", ") || "none"}
              </p>
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <p className="font-mono text-meta font-semibold">
                    Fields ({simResult.fields.length})
                  </p>
                  <ul className="mt-1 space-y-1 text-meta">
                    {simResult.fields.map((f) => (
                      <li key={f.field_key}>
                        <span className="font-mono">{f.field_key}</span> — {f.label} (
                        {f.widget_hint}){f.required ? " *" : ""}
                      </li>
                    ))}
                  </ul>
                </div>
                <div>
                  <p className="font-mono text-meta font-semibold">
                    Declarations ({simResult.declarations.length}) &amp; Attachments (
                    {simResult.required_attachments.length})
                  </p>
                  <ul className="mt-1 space-y-1 text-meta">
                    {simResult.declarations.map((d) => (
                      <li key={d.field_key}>
                        <span className="font-mono">{d.field_key}</span> — {d.label}
                      </li>
                    ))}
                    {simResult.required_attachments.map((a) => (
                      <li key={a.field_key}>
                        [doc] <span className="font-mono">{a.field_key}</span> — {a.label}
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
              <p className="font-mono text-meta text-ink-2">
                Matched rules:{" "}
                {simResult.applicable_rules.map((r) => r.rule_code).join(", ") || "none"} · Approval
                chain: {simResult.approval_chain.map((a) => a.policy_code).join(", ") || "default"}
              </p>
            </div>
          ) : null}

          <Hairline />

          <div className="flex flex-wrap items-end gap-4">
            <div className="min-w-72 flex-1">
              <Field id="pub-sum" label="Publish immutable configuration version">
                <Input
                  id="pub-sum"
                  placeholder="Summary of changes"
                  value={publishSummary}
                  onChange={(e) => setPublishSummary(e.target.value)}
                />
              </Field>
            </div>
            <Button
              onClick={() => publishMut.mutate(publishSummary)}
              disabled={publishMut.isPending}
            >
              Publish version
            </Button>
          </div>

          {(versionsQuery.data ?? []).length > 0 ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Version</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Summary</TableHead>
                  <TableHead>Published</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(versionsQuery.data ?? []).map((v) => (
                  <TableRow key={v.id}>
                    <TableCell className="font-mono text-meta">v{v.version}</TableCell>
                    <TableCell className="font-mono text-meta">{v.status}</TableCell>
                    <TableCell>{v.summary || "—"}</TableCell>
                    <TableCell className="font-mono text-meta">{v.published_at ?? "—"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : null}
        </TabsContent>

        <TabsContent value="proposals">
          <ProposalsTab />
        </TabsContent>
      </Tabs>
    </section>
  );
}
