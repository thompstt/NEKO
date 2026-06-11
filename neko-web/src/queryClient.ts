/**
 * Shared QueryClient + library cache invalidation, importable from non-React
 * modules (zustand stores, event handlers).
 */
import { QueryClient } from "@tanstack/react-query";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: false,
    },
  },
});

export const LIBRARY_KEY = ["library"] as const;

export function invalidateLibrary(): void {
  void queryClient.invalidateQueries({ queryKey: LIBRARY_KEY });
}
