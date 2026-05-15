import { fromApi } from "./caseConvert";
import type { ServerEvent } from "./types";

const DEBUG = localStorage.getItem("neko:debug") === "1";

function debugLog(...args: unknown[]) {
  if (DEBUG) console.debug("[neko:sse]", ...args);
}

export class EventStream {
  private controller: AbortController | null = null;
  private reconnectDelay = 1000;
  private maxReconnectDelay = 30000;
  private _autoReconnect = true;

  onEvent: (event: ServerEvent) => void = () => {};
  onConnected: () => void = () => {};
  onDisconnected: () => void = () => {};

  private getUrl(pageId?: string): string {
    const base = localStorage.getItem("serverUrl") || "";
    return pageId ? `${base}/api/events/${pageId}` : `${base}/api/events`;
  }

  private getHeaders(): Record<string, string> {
    const token = localStorage.getItem("authToken");
    return token ? { Authorization: `Bearer ${token}` } : {};
  }

  async connect(pageId?: string): Promise<void> {
    this.controller = new AbortController();
    try {
      const res = await fetch(this.getUrl(pageId), {
        headers: this.getHeaders(),
        signal: this.controller.signal,
      });
      if (!res.ok || !res.body) return;
      debugLog("connected");
      this.onConnected();
      this.reconnectDelay = 1000;

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split("\n");
        buffer = lines.pop()!;

        for (const line of lines) {
          if (line.startsWith("data: ")) {
            const json = line.slice(6).trim();
            if (json) {
              try {
                const event = fromApi<ServerEvent>(JSON.parse(json));
                debugLog("event", event.type, event);
                this.onEvent(event);
              } catch { /* skip malformed */ }
            }
          }
        }
      }
    } catch (err) {
      if ((err as Error).name === "AbortError") return;
    } finally {
      debugLog("disconnected");
      this.onDisconnected();
    }

    if (this._autoReconnect && !this.controller?.signal.aborted) {
      await new Promise((r) => setTimeout(r, this.reconnectDelay));
      this.reconnectDelay = Math.min(
        this.reconnectDelay * 2,
        this.maxReconnectDelay,
      );
      this.connect(pageId);
    }
  }

  disconnect(): void {
    this._autoReconnect = false;
    this.controller?.abort();
  }
}
