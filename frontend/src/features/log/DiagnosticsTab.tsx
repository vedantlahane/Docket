import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import { apiRequest } from "@/api/client";
import {
  clearLocalDiagnosticEvents,
  copyDebugReport,
  type DiagnosticEventDto,
  getLocalDiagnosticEvents,
} from "@/lib/observability";
import {
  Button,
  Empty,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/ui";

interface DiagnosticsResponse {
  events: DiagnosticEventDto[];
  summary: {
    total: number;
    errors: number;
    warnings: number;
    by_source: Record<string, number>;
  };
}

function levelColor(level: DiagnosticEventDto["level"]): string {
  if (level === "error") return "text-risk-high border-risk-high/40";
  if (level === "warn") return "text-risk-mid border-risk-mid/40";
  return "text-ink-2 border-line";
}

function formatTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function DiagnosticsTab() {
  const qc = useQueryClient();
  const [scope, setScope] = useState<"combined" | "browser">("combined");
  const [sourceFilter, setSourceFilter] = useState("all");
  const [levelFilter, setLevelFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [localTick, setLocalTick] = useState(0);

  const serverQuery = useQuery({
    queryKey: ["ops", "diagnostics"],
    queryFn: () => apiRequest<DiagnosticsResponse>("/api/v1/ops/diagnostics?limit=200"),
    refetchInterval: 15_000,
    retry: 0,
  });

  const clearMut = useMutation({
    mutationFn: () =>
      apiRequest<{ cleared: number }>("/api/v1/ops/diagnostics", { method: "DELETE" }),
    onSuccess: (res) => {
      clearLocalDiagnosticEvents();
      setLocalTick((n) => n + 1);
      toast.success(`Cleared ${res.cleared} server event(s) and browser log.`);
      void qc.invalidateQueries({ queryKey: ["ops", "diagnostics"] });
    },
    onError: () => {
      clearLocalDiagnosticEvents();
      setLocalTick((n) => n + 1);
      toast.success("Cleared browser diagnostics.");
    },
  });

  const mergedEvents = useMemo(() => {
    void localTick;
    const browserEvents = getLocalDiagnosticEvents();
    if (scope === "browser") return browserEvents;
    const serverEvents = serverQuery.data?.events ?? [];
    const byId = new Map<string, DiagnosticEventDto>();
    for (const ev of serverEvents) {
      byId.set(ev.id, ev);
    }
    for (const ev of browserEvents) {
      if (!byId.has(ev.id)) {
        byId.set(ev.id, ev);
      }
    }
    return [...byId.values()].sort((a, b) => (a.timestamp < b.timestamp ? 1 : -1));
  }, [localTick, scope, serverQuery.data?.events]);

  const counts = useMemo(() => {
    const out = { errors: 0, warnings: 0, frontend: 0, http: 0, backend: 0 };
    for (const ev of mergedEvents) {
      if (ev.level === "error") out.errors += 1;
      else if (ev.level === "warn") out.warnings += 1;
      out[ev.source] += 1;
    }
    return out;
  }, [mergedEvents]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return mergedEvents.filter((ev) => {
      if (sourceFilter !== "all" && ev.source !== sourceFilter) return false;
      if (levelFilter !== "all" && ev.level !== levelFilter) return false;
      if (!q) return true;
      const hay = [ev.event_type, ev.message, ev.path, ev.route, ev.request_id, ev.error_code]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });
  }, [levelFilter, mergedEvents, search, sourceFilter]);

  const handleDownloadJson = () => {
    const blob = new Blob([JSON.stringify(filtered, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `docket-diagnostics-${new Date().toISOString().slice(0, 19).replaceAll(":", "-")}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 border-y border-line py-4 sm:grid-cols-5">
        <div>
          <p className="font-mono text-meta uppercase text-ink-2">Errors</p>
          <p className="font-mono text-lead tabular-nums text-risk-high">{counts.errors}</p>
        </div>
        <div>
          <p className="font-mono text-meta uppercase text-ink-2">Warnings</p>
          <p className="font-mono text-lead tabular-nums text-risk-mid">{counts.warnings}</p>
        </div>
        <div>
          <p className="font-mono text-meta uppercase text-ink-2">Frontend</p>
          <p className="font-mono text-lead tabular-nums text-ink">{counts.frontend}</p>
        </div>
        <div>
          <p className="font-mono text-meta uppercase text-ink-2">HTTP</p>
          <p className="font-mono text-lead tabular-nums text-ink">{counts.http}</p>
        </div>
        <div>
          <p className="font-mono text-meta uppercase text-ink-2">Backend</p>
          <p className="font-mono text-lead tabular-nums text-ink">{counts.backend}</p>
        </div>
      </div>

      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <Select value={scope} onValueChange={(v) => setScope(v as "combined" | "browser")}>
            <SelectTrigger className="w-48 shrink-0 whitespace-nowrap" aria-label="Event scope">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="combined">Server + browser</SelectItem>
              <SelectItem value="browser">This browser only</SelectItem>
            </SelectContent>
          </Select>
          <Select value={sourceFilter} onValueChange={setSourceFilter}>
            <SelectTrigger className="w-36 shrink-0 whitespace-nowrap" aria-label="Source filter">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All sources</SelectItem>
              <SelectItem value="frontend">Frontend</SelectItem>
              <SelectItem value="http">HTTP</SelectItem>
              <SelectItem value="backend">Backend</SelectItem>
            </SelectContent>
          </Select>
          <Select value={levelFilter} onValueChange={setLevelFilter}>
            <SelectTrigger className="w-36 shrink-0 whitespace-nowrap" aria-label="Level filter">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All levels</SelectItem>
              <SelectItem value="error">Errors</SelectItem>
              <SelectItem value="warn">Warnings</SelectItem>
              <SelectItem value="info">Info</SelectItem>
            </SelectContent>
          </Select>
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search request_id, route, or message…"
            className="min-w-64 flex-1"
          />
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button
            variant="outline"
            size="compact"
            onClick={() => {
              setLocalTick((n) => n + 1);
              void serverQuery.refetch();
            }}
          >
            Refresh
          </Button>
          <Button
            variant="outline"
            size="compact"
            onClick={async () => {
              const ok = await copyDebugReport(undefined, { scope, count: filtered.length });
              toast[ok ? "success" : "error"](
                ok ? "Copied debug report." : "Could not access clipboard.",
              );
            }}
          >
            Copy report
          </Button>
          <Button variant="outline" size="compact" onClick={handleDownloadJson}>
            Export JSON
          </Button>
          <Button
            variant="text"
            size="compact"
            disabled={clearMut.isPending}
            onClick={() => clearMut.mutate()}
          >
            Clear
          </Button>
        </div>
      </div>

      {serverQuery.isError ? (
        <p className="border-l-2 border-risk-mid bg-paper-2/60 px-3 py-2 font-mono text-meta text-ink-2">
          Could not reach backend diagnostics endpoint — showing events captured in this browser.
        </p>
      ) : null}

      {filtered.length === 0 ? (
        <Empty
          message="No diagnostic events captured yet."
          detail="Frontend crashes, failed or slow API requests, and backend exceptions appear here automatically with X-Request-ID correlation."
        />
      ) : (
        <div className="divide-y divide-line border-y border-line">
          {filtered.map((ev) => {
            const isOpen = expandedId === ev.id;
            return (
              <div key={ev.id} className="py-3">
                <button
                  type="button"
                  onClick={() => setExpandedId(isOpen ? null : ev.id)}
                  className="flex w-full cursor-pointer flex-wrap items-baseline justify-between gap-2 text-left"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2 font-mono text-meta">
                      <span className={`border px-1.5 py-0.5 uppercase ${levelColor(ev.level)}`}>
                        {ev.level}
                      </span>
                      <span className="border border-line px-1.5 py-0.5 uppercase text-ink-2">
                        {ev.source}
                      </span>
                      <span className="text-ink">{ev.event_type}</span>
                      {ev.status_code ? (
                        <span className="text-ink-2">HTTP {ev.status_code}</span>
                      ) : null}
                      {ev.duration_ms !== null && ev.duration_ms !== undefined ? (
                        <span className="tabular-nums text-ink-2">
                          {Math.round(ev.duration_ms)}ms
                        </span>
                      ) : null}
                    </div>
                    <p className="truncate text-body text-ink">{ev.message}</p>
                    <p className="font-mono text-meta text-ink-3">
                      {ev.route ? `page: ${ev.route}` : ""}
                      {ev.path ? `${ev.route ? " · " : ""}${ev.method ?? ""} ${ev.path}` : ""}
                      {ev.request_id ? ` · req: ${ev.request_id}` : ""}
                    </p>
                  </div>
                  <span className="shrink-0 font-mono text-meta text-ink-3">
                    {formatTime(ev.timestamp)}
                  </span>
                </button>

                {isOpen ? (
                  <div className="mt-3 space-y-2 border-l-2 border-line pl-4">
                    {ev.stack ? (
                      <pre className="overflow-x-auto bg-paper-2/60 p-3 font-mono text-meta text-ink">
                        {ev.stack}
                      </pre>
                    ) : null}
                    {ev.context && Object.keys(ev.context).length > 0 ? (
                      <pre className="overflow-x-auto bg-paper-2/40 p-3 font-mono text-meta text-ink-2">
                        {JSON.stringify(ev.context, null, 2)}
                      </pre>
                    ) : null}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
