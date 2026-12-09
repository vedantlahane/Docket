import { tzName } from "@date-fns/tz";
import { format, isValid, parseISO } from "date-fns";

const amountFormatters = new Map<string, Intl.NumberFormat>();

function getAmountFormatter(currency: string): Intl.NumberFormat {
  const code = currency.toUpperCase();
  const cached = amountFormatters.get(code);
  if (cached) {
    return cached;
  }
  const formatter = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: code,
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  });
  amountFormatters.set(code, formatter);
  return formatter;
}

export function formatAmount(value: number | string | null | undefined, currency = "INR"): string {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  const num = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(num)) {
    return "—";
  }
  return getAmountFormatter(currency).format(num);
}

export function formatConfidence(score: number | null | undefined): string {
  if (score === null || score === undefined || !Number.isFinite(score)) {
    return "—";
  }
  return `${Math.round(score * 100)}%`;
}

function parseDateInput(input: string | Date | null | undefined): Date | null {
  if (!input) {
    return null;
  }
  const date = typeof input === "string" ? parseISO(input) : input;
  return isValid(date) ? date : null;
}

export function formatShortDate(input: string | Date | null | undefined): string {
  const date = parseDateInput(input);
  if (!date) {
    return "—";
  }
  return format(date, "dd MMM yyyy");
}

export function formatTimestamp(
  input: string | Date | null | undefined,
  options: { includeZone?: boolean } = {},
): string {
  const date = parseDateInput(input);
  if (!date) {
    return "—";
  }
  const base = format(date, "yyyy-MM-dd HH:mm:ss");
  if (!options.includeZone) {
    return base;
  }
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const zoneAbbr = tzName(timeZone, date, "short") || timeZone;
  return `${base} ${zoneAbbr}`;
}

export function sanitizeFilename(name: string | null | undefined): string {
  if (!name) {
    return "document";
  }
  const withoutControls = Array.from(name)
    .filter((ch) => {
      const code = ch.charCodeAt(0);
      return code >= 32 && code !== 127;
    })
    .join("");
  const basename = withoutControls.split(/[/\\]/).pop() ?? "";
  const cleaned = basename.replace(/[<>:"|?*]/g, "_").trim();
  return cleaned || "document";
}
