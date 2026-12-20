import { useEffect, useId, useState } from "react";
import {
  Button,
  Field,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  Textarea,
} from "@/ui";

export interface SchemaFieldOption {
  value?: unknown;
  label?: unknown;
}

export interface DynamicFieldWidgetProps {
  fieldKey: string;
  label: string;
  description?: string | null;
  fieldType: string;
  widgetHint: string;
  required?: boolean;
  options?: readonly SchemaFieldOption[];
  value: unknown;
  sourceExcerpt?: string | null;
  disabled?: boolean;
  onChange: (nextValue: unknown) => void;
  onFileUpload?: (file: File) => void;
  onConfirm?: () => void;
}

function normalizeOptions(options: readonly SchemaFieldOption[] | undefined) {
  return (options ?? [])
    .map((opt) => ({
      value: String(opt.value ?? "").trim(),
      label: String(opt.label ?? opt.value ?? "").trim(),
    }))
    .filter((opt) => opt.value.length > 0);
}

export function DynamicFieldWidget({
  fieldKey,
  label,
  description,
  fieldType,
  widgetHint,
  required,
  options,
  value,
  sourceExcerpt,
  disabled,
  onChange,
  onFileUpload,
  onConfirm,
}: DynamicFieldWidgetProps) {
  const inputId = useId();
  const [lookupFilter, setLookupFilter] = useState("");
  const normalizedOptions = normalizeOptions(options);
  const strValue = value === null || value === undefined ? "" : String(value);
  const [draftText, setDraftText] = useState(strValue);

  useEffect(() => {
    setDraftText(strValue);
  }, [strValue]);

  const commitDraftText = () => {
    if (draftText !== strValue) {
      onChange(draftText.trim());
    }
  };

  const hint = description || (sourceExcerpt ? `Policy: "${sourceExcerpt}"` : undefined);
  const labelText = required ? `${label} *` : label;

  if (widgetHint === "confirmation_card") {
    return (
      <div className="space-y-3 border border-ink bg-paper-2/70 p-4">
        <div className="space-y-1">
          <p className="text-body font-semibold text-ink">{label}</p>
          {description ? <p className="text-body text-ink-2">{description}</p> : null}
        </div>
        {onConfirm ? (
          <Button type="button" size="compact" disabled={disabled} onClick={onConfirm}>
            Confirm & Submit
          </Button>
        ) : null}
      </div>
    );
  }

  if (widgetHint === "file_dropzone" || fieldType === "file") {
    return (
      <Field id={inputId} label={labelText} hint={hint}>
        <label
          htmlFor={inputId}
          className="flex cursor-pointer items-center justify-between gap-3 border border-dashed border-ink-3/70 bg-paper px-3.5 py-2.5 text-body text-ink-2 transition-colors hover:border-ink hover:bg-paper-2/40 hover:text-ink"
        >
          <span className="truncate">Upload {label} (PDF, JPG, PNG)</span>
          <span className="shrink-0 font-mono text-meta uppercase text-ink">Browse</span>
          <input
            id={inputId}
            type="file"
            accept=".pdf,.png,.jpg,.jpeg"
            disabled={disabled}
            className="sr-only"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file && onFileUpload) {
                onFileUpload(file);
              }
              e.target.value = "";
            }}
          />
        </label>
      </Field>
    );
  }

  if (widgetHint === "checkbox" || widgetHint === "toggle" || fieldType === "boolean") {
    const checked = value === true;
    return (
      <div className="flex items-start justify-between gap-4 border border-line bg-paper px-3.5 py-3">
        <div className="min-w-0 space-y-0.5">
          <label htmlFor={inputId} className="text-body font-medium text-ink">
            {labelText}
          </label>
          {hint ? <p className="text-meta text-ink-2">{hint}</p> : null}
        </div>
        <Switch
          id={inputId}
          checked={checked}
          disabled={disabled}
          onCheckedChange={(next) => onChange(next)}
          aria-label={label}
        />
      </div>
    );
  }

  if (widgetHint === "select_cards") {
    if (normalizedOptions.length === 0) {
      return (
        <div className="space-y-1.5 border border-line bg-paper-2/40 px-3.5 py-3">
          <p className="text-body font-medium text-ink">{labelText}</p>
          <p className="text-meta text-ink-2">
            No options are configured yet. Attach a receipt or describe your expense below.
          </p>
        </div>
      );
    }
    return (
      <div className="space-y-2">
        <p className="font-mono text-meta text-ink-2">{labelText}</p>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {normalizedOptions.map((opt) => {
            const active = strValue === opt.value;
            return (
              <button
                key={`${fieldKey}-${opt.value}`}
                type="button"
                disabled={disabled}
                aria-pressed={active}
                onClick={() => onChange(opt.value)}
                className={`min-h-10 cursor-pointer border px-3 py-2 text-left text-body transition-colors focus-visible:outline-2 focus-visible:outline-ink ${
                  active
                    ? "border-ink bg-ink font-medium text-paper"
                    : "border-line bg-paper text-ink hover:border-ink hover:bg-paper-2/60"
                }`}
              >
                <span className="block truncate">{opt.label}</span>
              </button>
            );
          })}
        </div>
      </div>
    );
  }

  if (
    widgetHint === "dropdown" ||
    widgetHint === "lookup_search" ||
    widgetHint === "directory_search" ||
    fieldType === "select" ||
    fieldType === "lookup"
  ) {
    const filtered = lookupFilter.trim()
      ? normalizedOptions.filter(
          (opt) =>
            opt.label.toLowerCase().includes(lookupFilter.trim().toLowerCase()) ||
            opt.value.toLowerCase().includes(lookupFilter.trim().toLowerCase()),
        )
      : normalizedOptions;

    if (normalizedOptions.length === 0) {
      return (
        <Field id={inputId} label={labelText} hint={hint}>
          <Input
            id={inputId}
            type="text"
            disabled={disabled}
            value={draftText}
            placeholder={`Enter ${label.toLowerCase()}`}
            onChange={(e) => setDraftText(e.target.value)}
            onBlur={commitDraftText}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                commitDraftText();
              }
            }}
          />
        </Field>
      );
    }

    return (
      <Field id={inputId} label={labelText} hint={hint}>
        <div className="space-y-1.5">
          {(widgetHint === "lookup_search" || widgetHint === "directory_search") &&
          normalizedOptions.length > 6 ? (
            <Input
              type="text"
              value={lookupFilter}
              disabled={disabled}
              placeholder={`Filter ${label.toLowerCase()}...`}
              onChange={(e) => setLookupFilter(e.target.value)}
            />
          ) : null}
          <Select
            value={strValue || undefined}
            onValueChange={(next) => onChange(next)}
            disabled={disabled}
          >
            <SelectTrigger id={inputId}>
              <SelectValue placeholder={`Select ${label.toLowerCase()}`} />
            </SelectTrigger>
            <SelectContent>
              {filtered.map((opt) => (
                <SelectItem key={`${fieldKey}-${opt.value}`} value={opt.value}>
                  {opt.label === opt.value ? opt.label : `${opt.label} (${opt.value})`}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </Field>
    );
  }

  if (widgetHint === "textarea" || fieldType === "textarea") {
    return (
      <Field id={inputId} label={labelText} hint={hint}>
        <Textarea
          id={inputId}
          rows={2}
          disabled={disabled}
          value={draftText}
          placeholder={`Enter ${label.toLowerCase()}`}
          onChange={(e) => setDraftText(e.target.value)}
          onBlur={commitDraftText}
        />
      </Field>
    );
  }

  if (
    widgetHint === "number" ||
    widgetHint === "currency" ||
    fieldType === "number" ||
    fieldType === "money"
  ) {
    return (
      <Field id={inputId} label={labelText} hint={hint}>
        <Input
          id={inputId}
          type="number"
          step={fieldType === "money" || widgetHint === "currency" ? "0.01" : "any"}
          min="0"
          inputMode="decimal"
          disabled={disabled}
          className="font-mono tabular-nums"
          value={draftText}
          onChange={(e) => setDraftText(e.target.value)}
          onBlur={commitDraftText}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              commitDraftText();
            }
          }}
        />
      </Field>
    );
  }

  if (widgetHint === "date_picker" || fieldType === "date") {
    return (
      <Field id={inputId} label={labelText} hint={hint}>
        <Input
          id={inputId}
          type="date"
          disabled={disabled}
          value={draftText}
          onChange={(e) => {
            setDraftText(e.target.value);
            onChange(e.target.value);
          }}
        />
      </Field>
    );
  }

  return (
    <Field id={inputId} label={labelText} hint={hint}>
      <Input
        id={inputId}
        type="text"
        disabled={disabled}
        value={draftText}
        placeholder={fieldType === "gstin" ? "27AABCU9603R1ZM" : `Enter ${label.toLowerCase()}`}
        onChange={(e) => setDraftText(e.target.value)}
        onBlur={commitDraftText}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            commitDraftText();
          }
        }}
      />
    </Field>
  );
}
