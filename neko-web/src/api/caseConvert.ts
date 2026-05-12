export function fromApi<T = unknown>(data: unknown): T {
  if (Array.isArray(data)) return data.map(fromApi) as T;
  if (data !== null && typeof data === "object") {
    return Object.fromEntries(
      Object.entries(data as Record<string, unknown>).map(([k, v]) => [
        k.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase()),
        fromApi(v),
      ]),
    ) as T;
  }
  return data as T;
}

export function toApi(data: unknown): unknown {
  if (Array.isArray(data)) return data.map(toApi);
  if (data !== null && typeof data === "object") {
    return Object.fromEntries(
      Object.entries(data as Record<string, unknown>).map(([k, v]) => [
        k.replace(/[A-Z]/g, (c) => `_${c.toLowerCase()}`),
        toApi(v),
      ]),
    );
  }
  return data;
}
