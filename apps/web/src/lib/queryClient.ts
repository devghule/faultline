import { QueryClient } from "@tanstack/react-query";

import { isUnauthorized } from "@/lib/http";

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: (failures, error) => !isUnauthorized(error) && failures < 1,
        staleTime: 10_000,
        refetchOnWindowFocus: false,
      },
    },
  });
}
