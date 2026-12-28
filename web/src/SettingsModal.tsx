import { useEffect, useState } from "react";
import {
  AI_PROVIDER_DEFAULTS,
  type AiProvider,
  type AiSettings,
  type CliPreset,
} from "./aiConfig";
import { CategoryColorEditor } from "./ColorPanel";
import type { CategoryColorKey, CategoryColors } from "./i18n";
import { IconClose, IconHelp, IconPalette, IconSettings, IconSparkles } from "./Icons";
import type { LangPref, Locale } from "./types";

export type SettingsTab = "appearance" | "ai";

export function SettingsModal({
  locale,
  langPref,
  onChangeLang,
  colors,
  focusColorKey,
  onChangeColors,
  aiSettings,
  onChangeAiSettings,
  publicDemo,
  initialTab,
  onReplayHints,
  onClose,
}: {
  locale: Locale;
  langPref: LangPref;
  onChangeLang: (next: LangPref) => void;
  colors: CategoryColors;
  focusColorKey: CategoryColorKey | null;
  onChangeColors: (next: CategoryColors) => void;
  aiSettings: AiSettings;
  onChangeAiSettings: (next: AiSettings) => void;
  publicDemo: boolean;
  initialTab: SettingsTab;
  onReplayHints: () => void;
  onClose: () => void;
}) {
  const tr = locale === "tr";
  const [tab, setTab] = useState<SettingsTab>(initialTab);
  const [draft, setDraft] = useState<AiSettings>(aiSettings);
  const [showKey, setShowKey] = useState(false);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  useEffect(() => {
    setDraft(aiSettings);
  }, [aiSettings]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const providerMeta = AI_PROVIDER_DEFAULTS[draft.provider];

  const handleProviderChange = (nextProv: AiProvider) => {
    const meta = AI_PROVIDER_DEFAULTS[nextProv];
    setDraft((prev) => ({
      ...prev,
      provider: nextProv,
      model: meta.defaultModel,
      baseUrl: meta.defaultBaseUrl,
    }));
  };

  const commitAi = (enableDock?: boolean) => {
    const next: AiSettings = {
      ...draft,
      enabled: enableDock !== undefined ? enableDock : draft.enabled,
    };
    setDraft(next);
    onChangeAiSettings(next);
    setSavedNotice(
      next.enabled
        ? tr
          ? "Kaydedildi — Sağ AI Ajan paneli açıldı."
          : "Saved — Right AI Agent panel enabled."
        : tr
          ? "Kaydedildi — Sağ panel gizli tutuluyor."
          : "Saved — Right AI panel stays hidden.",
    );
    window.setTimeout(() => setSavedNotice(null), 2600);
  };

  return (
    <div
      className="modal-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="settings-modal" role="dialog" aria-modal="true" aria-label={tr ? "Ayarlar" : "Settings"}>
        <div className="settings-head">
          <div className="settings-title-wrap">
            <span className="settings-icon-box">
              <IconSettings />
            </span>
            <div>
              <h2>{tr ? "Ayarlar" : "Settings"}</h2>
              <p className="muted small">
                {tr
                  ? "Kategori renkleri, dil, tanıtım ipuçları ve BYOK AI Ajan / CLI bağlantısı"
                  : "Category colors, language, onboarding hints, and BYOK AI Agent / CLI connection"}
              </p>
            </div>
          </div>
          <button type="button" className="btn-ghost" onClick={onClose} aria-label={tr ? "Kapat" : "Close"}>
            <IconClose />
          </button>
        </div>

        <div className="settings-tabs">
          <button
            type="button"
            className={tab === "appearance" ? "settings-tab active" : "settings-tab"}
            onClick={() => setTab("appearance")}
          >
            <IconPalette />
            <span>{tr ? "Görünüm & Renkler" : "Appearance & Colors"}</span>
          </button>
          <button
            type="button"
            className={tab === "ai" ? "settings-tab active" : "settings-tab"}
            onClick={() => setTab("ai")}
          >
            <IconSparkles />
            <span>{tr ? "AI Ajan & CLI (BYOK)" : "AI Agent & CLI (BYOK)"}</span>
            {aiSettings.enabled && <span className="settings-pill-on">{tr ? "Açık" : "On"}</span>}
          </button>
        </div>

        <div className="settings-body">
          {tab === "appearance" ? (
            <div className="settings-section-stack">
              <div className="settings-card-row">
                <div>
                  <b>{tr ? "Arayüz Dili" : "Interface Language"}</b>
                  <p className="muted small">
                    {tr ? "Türkçe, İngilizce veya sistem diline göre otomatik." : "Turkish, English, or match system locale."}
                  </p>
                </div>
                <select
                  className="settings-select"
                  value={langPref}
                  onChange={(e) => onChangeLang(e.target.value as LangPref)}
                >
                  <option value="tr">Türkçe (TR)</option>
                  <option value="en">English (EN)</option>
                  <option value="auto">Auto ({locale.toUpperCase()})</option>
                </select>
              </div>

              <div className="settings-card-row">
                <div>
                  <b>{tr ? "Tanıtım İpuçları (Hint Box)" : "Onboarding Hint Tour"}</b>
                  <p className="muted small">
                    {tr
                      ? "Özellikleri adım adım tanıtan rehber kutusunu yeniden aç."
                      : "Reopen the interactive step-by-step feature guide."}
                  </p>
                </div>
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => {
                    onClose();
                    onReplayHints();
                  }}
                >
                  <IconHelp /> {tr ? "Rehberi Göster" : "Show Guide"}
                </button>
              </div>

              <div className="settings-block">
                <div className="settings-block-head">
                  <b>{tr ? "Kategori Renkleri" : "Category Colors"}</b>
                  <span className="muted small">
                    {tr
                      ? "İpucu: Sol bardaki renkli yuvarlaklara tıklayarak veya sağ tıklayarak da değiştirebilirsin."
                      : "Tip: You can also click any colored dot or right-click a layer in the left sidebar."}
                  </span>
                </div>
                <CategoryColorEditor
                  locale={locale}
                  colors={colors}
                  focusKey={focusColorKey}
                  onChange={onChangeColors}
                />
              </div>
            </div>
          ) : (
            <div className="settings-section-stack">
              <div className="settings-callout">
                <b>{tr ? "Kendi Ajanını Bağla (BYOK — Ücretsiz Kota Değil)" : "Bring Your Own Key / Agent (BYOK)"}</b>
                <p className="muted small">
                  {tr
                    ? "Bu bölüm kapalıyken arayüz sade kalır. Kendi OpenAI, Anthropic (Claude), Google Gemini, Ollama anahtarını veya PC'ndeki CLI ajanını (Claude Code, Codex, Gemini CLI, agy) eklediğinde en sağda yeni bir AI Ajan paneli açılır. Ajan kodu yazar ve justforcoder ile anında test/analiz eder. API anahtarın yalnızca tarayıcında saklanır."
                    : "While off, the layout stays clean and unchanged. Enable this and connect your own OpenAI, Anthropic (Claude), Google Gemini, Ollama key or local CLI agent (Claude Code, Codex, Gemini CLI, agy) to unlock the far-right AI Agent panel. The agent edits code and verifies it live with justforcoder. Your key stays in your browser only."}
                </p>
              </div>

              {publicDemo && (
                <div className="settings-warn-box">
                  {tr
                    ? "Public demo modunda AI ajan çalıştırma kapalıdır; yerel kurulumda veya masaüstü uygulamada kullanabilirsin."
                    : "AI agent execution is disabled in public demo mode; use it in your local or desktop installation."}
                </div>
              )}

              <label className="settings-toggle-row">
                <div>
                  <b>{tr ? "Sağ AI Ajan & CLI Panelini Etkinleştir" : "Enable Right-Side AI Agent & CLI Panel"}</b>
                  <p className="muted small">
                    {tr
                      ? "Kapalıyken en sağdaki AI bölümü hiç görünmez."
                      : "When off, the far-right AI panel is completely hidden."}
                  </p>
                </div>
                <input
                  type="checkbox"
                  checked={draft.enabled}
                  onChange={(e) => setDraft((prev) => ({ ...prev, enabled: e.target.checked }))}
                />
              </label>

              <div className="settings-grid-2">
                <label className="settings-field">
                  <span>{tr ? "Varsayılan Mod" : "Default Mode"}</span>
                  <select
                    className="settings-select"
                    value={draft.mode}
                    onChange={(e) => setDraft((prev) => ({ ...prev, mode: e.target.value as "api" | "cli" }))}
                  >
                    <option value="api">{tr ? "API Ajanı (BYOK)" : "API Agent (BYOK)"}</option>
                    <option value="cli">{tr ? "Lokal CLI / MCP Köprüsü" : "Local CLI / MCP Bridge"}</option>
                  </select>
                </label>

                <label className="settings-field">
                  <span>{tr ? "API Sağlayıcı" : "API Provider"}</span>
                  <select
                    className="settings-select"
                    value={draft.provider}
                    onChange={(e) => handleProviderChange(e.target.value as AiProvider)}
                  >
                    <option value="openai">{AI_PROVIDER_DEFAULTS.openai.label}</option>
                    <option value="anthropic">{AI_PROVIDER_DEFAULTS.anthropic.label}</option>
                    <option value="gemini">{AI_PROVIDER_DEFAULTS.gemini.label}</option>
                  </select>
                </label>
              </div>

              <div className="settings-grid-2">
                <label className="settings-field">
                  <span>{tr ? "Model Adı" : "Model Name"}</span>
                  <input
                    className="settings-input mono"
                    value={draft.model}
                    onChange={(e) => setDraft((prev) => ({ ...prev, model: e.target.value }))}
                    placeholder={providerMeta.defaultModel}
                  />
                  <div className="settings-chip-row">
                    {providerMeta.modelHints.map((m) => (
                      <button
                        key={m}
                        type="button"
                        className={draft.model === m ? "mini-chip on" : "mini-chip"}
                        onClick={() => setDraft((prev) => ({ ...prev, model: m }))}
                      >
                        {m}
                      </button>
                    ))}
                  </div>
                </label>

                <label className="settings-field">
                  <span>{tr ? "API Anahtarı (Yalnızca Tarayıcıda)" : "API Key (Browser-Only)"}</span>
                  <div className="settings-secret-wrap">
                    <input
                      type={showKey ? "text" : "password"}
                      className="settings-input mono"
                      value={draft.apiKey}
                      onChange={(e) => setDraft((prev) => ({ ...prev, apiKey: e.target.value }))}
                      placeholder={draft.provider === "openai" ? "sk-... (Ollama için boş bırakılabilir)" : "API key..."}
                      autoComplete="off"
                    />
                    <button
                      type="button"
                      className="inline-btn"
                      onClick={() => setShowKey((v) => !v)}
                    >
                      {showKey ? (tr ? "Gizle" : "Hide") : (tr ? "Göster" : "Show")}
                    </button>
                  </div>
                </label>
              </div>

              <label className="settings-field">
                <span>{tr ? "Özel Base URL (İsteğe Bağlı — OpenRouter, Ollama, LM Studio)" : "Custom Base URL (Optional — OpenRouter, Ollama, LM Studio)"}</span>
                <input
                  className="settings-input mono"
                  value={draft.baseUrl}
                  onChange={(e) => setDraft((prev) => ({ ...prev, baseUrl: e.target.value }))}
                  placeholder={providerMeta.placeholderUrl}
                />
              </label>

              <div className="settings-grid-2">
                <label className="settings-field">
                  <span>{tr ? "Lokal CLI Ajanı" : "Local CLI Agent"}</span>
                  <select
                    className="settings-select"
                    value={draft.cliPreset}
                    onChange={(e) => setDraft((prev) => ({ ...prev, cliPreset: e.target.value as CliPreset }))}
                  >
                    <option value="claude">Claude Code (`claude`)</option>
                    <option value="codex">OpenAI Codex (`codex`)</option>
                    <option value="gemini">Gemini CLI (`gemini`)</option>
                    <option value="agy">Antigravity CLI (`agy`)</option>
                    <option value="custom">{tr ? "Özel Komut" : "Custom Command"}</option>
                  </select>
                </label>

                {draft.cliPreset === "custom" ? (
                  <label className="settings-field">
                    <span>{tr ? "Özel CLI Komutu ({prompt} ile)" : "Custom CLI Command (with {prompt})"}</span>
                    <input
                      className="settings-input mono"
                      value={draft.customCliCmd}
                      onChange={(e) => setDraft((prev) => ({ ...prev, customCliCmd: e.target.value }))}
                      placeholder='my-agent --prompt "{prompt}"'
                    />
                  </label>
                ) : (
                  <label className="settings-toggle-row compact">
                    <div>
                      <b>{tr ? "Düzenlemeleri Otomatik Uygula" : "Auto-Apply File Edits"}</b>
                      <p className="muted small">
                        {tr
                          ? "Kapalıyken (önerilen) her değişiklik için onay kartı gösterilir."
                          : "When off (recommended), edits appear as reviewable diff cards."}
                      </p>
                    </div>
                    <input
                      type="checkbox"
                      checked={draft.autoApply}
                      onChange={(e) => setDraft((prev) => ({ ...prev, autoApply: e.target.checked }))}
                    />
                  </label>
                )}
              </div>

              {savedNotice && <div className="settings-saved-msg">{savedNotice}</div>}

              <div className="settings-footer-actions">
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => commitAi(false)}
                >
                  {tr ? "Kaydet (Paneli Gizle)" : "Save (Keep Panel Hidden)"}
                </button>
                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => {
                    commitAi(true);
                    onClose();
                  }}
                >
                  <IconSparkles /> {tr ? "Kaydet ve Sağ AI Panelini Aç" : "Save & Open Right AI Panel"}
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
