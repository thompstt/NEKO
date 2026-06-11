/**
 * Vitest setup — makes @testing-library/dom's fake-timer detection work.
 *
 * @testing-library/dom checks `typeof jest !== 'undefined'` to decide whether
 * to advance its internal `waitFor` polling timers via `jest.advanceTimersByTime`.
 * Vitest exposes `vi` but not `jest`, so without this shim `waitFor` deadlocks
 * when `vi.useFakeTimers()` is active. Aliasing `jest = vi` lets testing-library
 * call `jest.advanceTimersByTime` which resolves to `vi.advanceTimersByTime`.
 */
import { vi } from "vitest";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
(globalThis as any).jest = vi;
