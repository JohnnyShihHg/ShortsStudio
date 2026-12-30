export interface ContextItem {
  kind: string;
  id: string;
  label?: string;
  data?: Record<string, unknown>;
}

export interface ToolResult {
  content?: Array<{ type: string; text?: string }>;
  structuredContent?: Record<string, unknown>;
  isError?: boolean;
}

export interface HostCapabilities {
  canSendMessage: boolean;
  canAttachContext: boolean;
  canImportFile: boolean;
  mediaMode: "http" | "blob" | "none";
}

export interface HostBridge {
  callTool(name: string, args: Record<string, unknown>): Promise<ToolResult>;
  attachContext(items: ContextItem[]): Promise<void>;
  sendMessage(text: string): Promise<void>;
  onToolResult(cb: (result: ToolResult) => void): void;
  mediaUrl(assetId: string, kind: "proxy" | "thumb"): Promise<string>;
  capabilities(): HostCapabilities;
}
