import { useQuery } from "@tanstack/react-query";
import { docketPorts } from "@/api";

export function useClaimTraceQuery(claimId: string) {
  return useQuery({
    queryKey: ["claim-trace", claimId],
    queryFn: () => docketPorts.claims.getTrace(claimId),
    enabled: Boolean(claimId),
  });
}
