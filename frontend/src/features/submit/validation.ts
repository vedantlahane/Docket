import type { FileRejection } from "react-dropzone";

export const MAX_INVOICE_SIZE_BYTES = 10 * 1024 * 1024;

export function formatFileRejectError(rejections: FileRejection[]): string | null {
  const first = rejections[0];
  if (!first) {
    return null;
  }
  const code = first.errors[0]?.code;
  if (code === "file-too-large") {
    return `${first.file.name} exceeds the 10 MB limit.`;
  }
  if (code === "file-invalid-type") {
    return `${first.file.name} was rejected. Only PDF, JPG, and PNG files are accepted.`;
  }
  return first.errors[0]?.message ?? `${first.file.name} could not be added.`;
}
