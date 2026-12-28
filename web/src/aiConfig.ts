/** Client-only BYOK AI Agent & Onboarding Hint preferences (never stored on server). */

export type AiProvider = "openai" | "anthropic" | "gemini";
export type AiMode = "api" | "cli";
export type CliPreset = "claude" | "codex" | "gemini" | "agy" | "custom";

export interface AiSettings {
  enabled: boolean;
  mode: AiMode;
  provider: AiProvider;
  model: string;
  baseUrl: string;
  apiKey: string;
  autoApply: boolean;
  cliPreset: CliPreset;
  customCliCmd: string;
}

export const AI_PROVIDER_DEFAULTS: Record<
  AiProvider,
  { label: string; defaultModel: string; defaultBaseUrl: string; placeholderUrl: string; modelHints: string[] }
> = {
  openai: {
    label: "OpenAI / Compatible (OpenRouter, DeepSeek, Ollama)",
    defaultModel: "gpt-4.1-mini",
    defaultBaseUrl: "",
    placeholderUrl: "https://api.openai.com/v1  (or http://localhost:11434/v1)",
    modelHints: ["gpt-4.1-mini", "gpt-4.1", "o4-mini", "deepseek-chat", "qwen2.5-coder:14b"],
  },
  anthropic: {
    label: "Anthropic (Claude)",
    defaultModel: "claude-sonnet-4-5",
    defaultBaseUrl: "",
    placeholderUrl: "https://api.anthropic.com",
    modelHints: ["claude-sonnet-4-5", "claude-opus-4-1", "claude-3-7-sonnet-latest"],
  },
  gemini: {
    label: "Google Gemini",
    defaultModel: "gemini-2.5-flash",
    defaultBaseUrl: "",
    placeholderUrl: "https://generativelanguage.googleapis.com/v1beta",
    modelHints: ["gemini-2.5-flash", "gemini-2.5-pro"],
  },
};

export const DEFAULT_AI_SETTINGS: AiSettings = {
  enabled: false,
  mode: "api",
  provider: "openai",
  model: "gpt-4.1-mini",
  baseUrl: "",
  apiKey: "",
  autoApply: false,
  cliPreset: "claude",
  customCliCmd: "",
};

const AI_SETTINGS_KEY = "jfu_byok_ai_settings_v1";
const HINT_TOUR_SEEN_KEY = "jfu_hint_tour_seen_v1";
const SIDEBAR_COLOR_HINT_KEY = "jfu_sidebar_color_hint_dismissed_v1";

export function loadAiSettings(): AiSettings {
  try {
    const raw = JSON.parse(localStorage.getItem(AI_SETTINGS_KEY) ?? "null");
    if (!raw || typeof raw !== "object") return { ...DEFAULT_AI_SETTINGS };
    const provider: AiProvider =
      raw.provider === "anthropic" || raw.provider === "gemini" || raw.provider === "openai"
        ? raw.provider
        : "openai";
    const mode: AiMode = raw.mode === "cli" ? "cli" : "api";
    const cliPreset: CliPreset =
      raw.cliPreset === "claude" ||
      raw.cliPreset === "codex" ||
      raw.cliPreset === "gemini" ||
      raw.cliPreset === "agy" ||
      raw.cliPreset === "custom"
        ? raw.cliPreset
        : "claude";
    return {
      enabled: Boolean(raw.enabled),
      mode,
      provider,
      model: typeof raw.model === "string" && raw.model.trim() ? raw.model : AI_PROVIDER_DEFAULTS[provider].defaultModel,
      baseUrl: typeof raw.baseUrl === "string" ? raw.baseUrl : "",
      apiKey: typeof raw.apiKey === "string" ? raw.apiKey : "",
      autoApply: Boolean(raw.autoApply),
      cliPreset,
      customCliCmd: typeof raw.customCliCmd === "string" ? raw.customCliCmd : "",
    };
  } catch {
    return { ...DEFAULT_AI_SETTINGS };
  }
}

export function saveAiSettings(settings: AiSettings): void {
  try {
    localStorage.setItem(AI_SETTINGS_KEY, JSON.stringify(settings));
  } catch {
    // ignore storage errors
  }
}

export function loadHintTourSeen(): boolean {
  try {
    return localStorage.getItem(HINT_TOUR_SEEN_KEY) === "1";
  } catch {
    return false;
  }
}

export function saveHintTourSeen(seen: boolean): void {
  try {
    if (seen) localStorage.setItem(HINT_TOUR_SEEN_KEY, "1");
    else localStorage.removeItem(HINT_TOUR_SEEN_KEY);
  } catch {
    // ignore
  }
}

export function loadSidebarColorHintDismissed(): boolean {
  try {
    return localStorage.getItem(SIDEBAR_COLOR_HINT_KEY) === "1";
  } catch {
    return false;
  }
}

export function dismissSidebarColorHint(): void {
  try {
    localStorage.setItem(SIDEBAR_COLOR_HINT_KEY, "1");
  } catch {
    // ignore
  }
}
