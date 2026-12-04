import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { fetchMe, logout } from "@/services/auth";

export const meQueryKey = ["auth", "me"] as const;

export const useMe = () =>
  useQuery({ queryKey: meQueryKey, queryFn: fetchMe, staleTime: 5 * 60_000 });

export function useLogout() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: logout,
    onSuccess: () => client.resetQueries({ queryKey: meQueryKey }),
  });
}
