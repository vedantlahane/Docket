import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { docketPorts } from "@/api";
import type { BoundingBox, ClaimDetail, ExtractedField, ManualCorrectionIn } from "@/api/schemas";
import { useClaimDetailQuery } from "@/features/claim/useClaim";

export type FixFieldKey =
  | "vendor_name"
  | "invoice_number"
  | "invoice_date"
  | "subtotal"
  | "tax_amount"
  | "total_amount"
  | "category";

export interface OrderedFixField {
  key: FixFieldKey;
  label: string;
  initialValue: string;
  confidence: number;
  bbox: BoundingBox | null;
  needsReview: boolean;
  isMissing: boolean;
  isNumeric: boolean;
}

const CORE_FIELD_DEFS: ReadonlyArray<{
  key: FixFieldKey;
  label: string;
  isNumeric: boolean;
  defaultBbox: BoundingBox;
}> = [
  {
    key: "vendor_name",
    label: "Vendor",
    isNumeric: false,
    defaultBbox: { page: 1, x: 0.08, y: 0.14, width: 0.52, height: 0.05 },
  },
  {
    key: "invoice_number",
    label: "Invoice number",
    isNumeric: false,
    defaultBbox: { page: 1, x: 0.62, y: 0.14, width: 0.28, height: 0.05 },
  },
  {
    key: "invoice_date",
    label: "Invoice date",
    isNumeric: false,
    defaultBbox: { page: 1, x: 0.62, y: 0.21, width: 0.25, height: 0.04 },
  },
  {
    key: "subtotal",
    label: "Subtotal",
    isNumeric: true,
    defaultBbox: { page: 1, x: 0.66, y: 0.66, width: 0.22, height: 0.04 },
  },
  {
    key: "tax_amount",
    label: "Tax",
    isNumeric: true,
    defaultBbox: { page: 1, x: 0.66, y: 0.72, width: 0.22, height: 0.04 },
  },
  {
    key: "total_amount",
    label: "Total amount",
    isNumeric: true,
    defaultBbox: { page: 1, x: 0.64, y: 0.79, width: 0.26, height: 0.05 },
  },
  {
    key: "category",
    label: "Category",
    isNumeric: false,
    defaultBbox: { page: 1, x: 0.08, y: 0.29, width: 0.34, height: 0.04 },
  },
];

function getClaimFallbackValue(claim: ClaimDetail, key: FixFieldKey): string {
  switch (key) {
    case "vendor_name":
      return claim.vendorName ?? "";
    case "invoice_number":
      return claim.invoiceNumber ?? "";
    case "invoice_date":
      return claim.invoiceDate ?? "";
    case "subtotal":
      return String(claim.subtotal);
    case "tax_amount":
      return String(claim.taxAmount);
    case "total_amount":
      return String(claim.totalAmount);
    case "category":
      return claim.category;
  }
}

export function buildOrderedFixFields(claim: ClaimDetail): OrderedFixField[] {
  const extractedByKey = new Map<string, ExtractedField>();
  for (const field of claim.extractedFields) {
    extractedByKey.set(field.key, field);
  }

  const items: OrderedFixField[] = CORE_FIELD_DEFS.map((def) => {
    const extracted = extractedByKey.get(def.key);
    const fallbackValue = getClaimFallbackValue(claim, def.key);
    const rawValue = extracted?.value ?? (fallbackValue !== "" ? fallbackValue : null);
    const initialValue = rawValue ?? "";
    const confidence = extracted ? extracted.confidence : initialValue ? 0.9 : 0;
    const isMissing = initialValue.trim() === "" || claim.missingFields.includes(def.key);
    const needsReview = isMissing || confidence < 0.8;

    return {
      key: def.key,
      label: extracted?.label ?? def.label,
      initialValue,
      confidence,
      bbox: extracted?.bbox ?? def.defaultBbox,
      needsReview,
      isMissing,
      isNumeric: def.isNumeric,
    };
  });

  items.sort((a, b) => {
    if (a.isMissing !== b.isMissing) {
      return a.isMissing ? -1 : 1;
    }
    if (a.needsReview !== b.needsReview) {
      return a.needsReview ? -1 : 1;
    }
    return a.confidence - b.confidence;
  });

  return items;
}

export function useFixFieldsClaimQuery(claimId: string) {
  return useClaimDetailQuery(claimId);
}

export function useDocumentPreviewUrlQuery(documentId: string | undefined) {
  const query = useQuery({
    queryKey: ["document-object-url", documentId],
    enabled: Boolean(documentId),
    staleTime: 60_000,
    queryFn: async () => {
      if (!documentId) {
        throw new Error("Document ID missing.");
      }
      return docketPorts.claims.getDocumentObjectUrl(documentId);
    },
  });

  const url = query.data;
  useEffect(() => {
    if (!url?.startsWith("blob:")) {
      return;
    }
    return () => {
      URL.revokeObjectURL(url);
    };
  }, [url]);

  return query;
}

export function useResumeClaimMutation(claimId: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (input: ManualCorrectionIn) => docketPorts.claims.manualCorrection(claimId, input),
    onSuccess: async (updated) => {
      queryClient.setQueryData(["claims", "detail", claimId], updated);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["claims", "detail", claimId] }),
        queryClient.invalidateQueries({ queryKey: ["claims"] }),
        queryClient.invalidateQueries({ queryKey: ["reviews", "queue"] }),
        queryClient.invalidateQueries({ queryKey: ["audit"] }),
        queryClient.invalidateQueries({ queryKey: ["insights"] }),
      ]);
    },
  });
}
