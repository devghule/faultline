import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { breakSomething, fetchCosts, fetchDemoStatus } from "@/services/demo";

const key = ["demo"] as const;

export const useDemoStatus = () =>
  useQuery({ queryKey: key, queryFn: fetchDemoStatus, refetchInterval: 5000 });

export function useBreakSomething() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: breakSomething,
    onSettled: () => client.invalidateQueries({ queryKey: key }),
  });
}

export const useCosts = () =>
  useQuery({ queryKey: ["costs"], queryFn: fetchCosts, refetchInterval: 60_000 });
