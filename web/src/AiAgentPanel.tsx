import { useEffect, useRef, useState } from "react";
import type { AiSettings } from "./aiConfig";
import { IconClose, IconSend, IconSettings, IconSparkles, IconTerminal } from "./Icons";
import type { GNode, Locale } from "./types";

interface ToolTraceItem {
  tool: string;
  ok: boolean;
  summary: string;
}

interface PendingEdit {
  id: string;
  path: string;
  summary: string;
  content: string;
  diff: string;
  is_new?: boolean;
  status?: "pending" | "applied" | "rejected";
  resultNote?: string;
}

interface PendingCommand {
  id: string;
  command: string;
  reason: string;
  status?: "pending" | "ran" | "rejected";
  output?: string;
  exitCode?: number;
}

interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  toolTrace?: ToolTraceItem[];
  edits?: PendingEdit[];
  commands?: PendingCommand[];
}

interface CliPresetInfo {
  id: string;
  label: string;
  binary: string;
  installed: boolean;
  mcp_snippet: string;
}

interface CliInfoResp {
  root: string;
  presets: CliPresetInfo[];
  mcp_json: string;
}

export function AiAgentPanel({
  locale,
  settings,
  onChangeSettings,
  selectedNode,
  hasProject,
  publicDemo,
  onProjectUpdated,
  onOpenEditor,
  onOpenSettings,
  onHidePanel,
}: {
  locale: Locale;
  settings: AiSettings;
  onChangeSettings: (next: AiSettings) => void;
  selectedNode: GNode | null;
  hasProject: boolean;
  publicDemo: boolean;
  onProjectUpdated: () => Promise<void> | void;
  onOpenEditor: (file: string, line?: number) => void;
  onOpenSettings: () => void;
  onHidePanel: () => void;
}) {
  const tr = locale === "tr";
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [cliInfo, setCliInfo] = useState<CliInfoResp | null>(null);
  const [cliOutput, setCliOutput] = useState<{ command: string; exit_code: number; stdout: string; stderr: string } | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, busy, cliOutput]);

  useEffect(() => {
    if (settings.mode !== "cli") return;
    let cancelled = false;
    fetch("/api/ai/cli-info")
      .then((r) => (r.ok ? (r.json() as Promise<CliInfoResp>) : null))
      .catch(() => null)
      .then((d) => {
        if (!cancelled && d) setCliInfo(d);
      });
    return () => {
      cancelled = true;
    };
  }, [settings.mode, hasProject]);

  const copyText = (id: string, text: string) => {
    navigator.clipboard?.writeText(text).catch(() => {});
    setCopiedId(id);
    window.setTimeout(() => setCopiedId((cur) => (cur === id ? null : cur)), 1600);
  };

  const sendApiPrompt = async (promptText?: string) => {
    const text = (promptText ?? input).trim();
    if (!text || busy) return;
    if (!hasProject) {
      setMessages((prev) => [
        ...prev,
        {
          id: `sys_${Date.now()}`,
          role: "system",
          content: tr ? "Önce bir proje içe aktar." : "Import a project first.",
        },
      ]);
      return;
    }
    if (!settings.apiKey.trim() && !settings.baseUrl.trim()) {
      setMessages((prev) => [
        ...prev,
        {
          id: `sys_${Date.now()}`,
          role: "system",
          content: tr
            ? "Önce Ayarlar → AI Ajan & CLI bölümünden kendi API anahtarını (veya lokal Ollama URL'ini) gir."
            : "Configure your API key (or local Ollama Base URL) in Settings → AI Agent & CLI first.",
        },
      ]);
      return;
    }

    const userMsg: ChatMessage = { id: `u_${Date.now()}`, role: "user", content: text };
    const nextHistory = [...messages, userMsg];
    setMessages(nextHistory);
    setInput("");
    setBusy(true);

    try {
      const apiMessages = nextHistory
        .filter((m) => m.role === "user" || m.role === "assistant")
        .map((m) => ({ role: m.role, content: m.content }));

      const r = await fetch("/api/ai/chat", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-AI-Api-Key": settings.apiKey,
        },
        body: JSON.stringify({
          provider: settings.provider,
          model: settings.model,
          base_url: settings.baseUrl,
          auto_apply: settings.autoApply,
          messages: apiMessages,
        }),
      });
      const body = await r.json().catch(() => ({ detail: r.statusText }));
      if (!r.ok) {
        throw new Error(body.detail || r.statusText);
      }

      const assistantMsg: ChatMessage = {
        id: `a_${Date.now()}`,
        role: "assistant",
        content: String(body.reply ?? ""),
        toolTrace: Array.isArray(body.tool_trace) ? body.tool_trace : [],
        edits: Array.isArray(body.pending_edits)
          ? body.pending_edits.map((e: PendingEdit) => ({ ...e, status: "pending" as const }))
          : [],
        commands: Array.isArray(body.pending_commands)
          ? body.pending_commands.map((c: PendingCommand) => ({ ...c, status: "pending" as const }))
          : [],
      };
      setMessages((prev) => [...prev, assistantMsg]);
      if (body.reanalyzed) {
        await onProjectUpdated();
      }
    } catch (e) {
      setMessages((prev) => [
        ...prev,
        {
          id: `err_${Date.now()}`,
          role: "system",
          content: `${tr ? "Hata" : "Error"}: ${e instanceof Error ? e.message : String(e)}`,
        },
      ]);
    } finally {
      setBusy(false);
    }
  };

  const applyPendingEdit = async (msgId: string, edit: PendingEdit) => {
    setBusy(true);
    try {
      const r = await fetch("/api/ai/apply-edit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: edit.path, content: edit.content }),
      });
      const body = await r.json().catch(() => ({ detail: r.statusText }));
      if (!r.ok) throw new Error(body.detail || r.statusText);

      const note = tr
        ? `Uygulandı & yeniden analiz edildi (${body.syntax_error_files} syntax hatası, ${body.warnings_count} bulgu).`
        : `Applied & re-analyzed (${body.syntax_error_files} syntax errors, ${body.warnings_count} warnings).`;

      setMessages((prev) =>
        prev.map((m) =>
          m.id !== msgId
            ? m
            : {
                ...m,
                edits: (m.edits ?? []).map((e) => (e.id === edit.id ? { ...e, status: "applied", resultNote: note } : e)),
              },
        ),
      );
      await onProjectUpdated();
    } catch (e) {
      const errText = e instanceof Error ? e.message : String(e);
      setMessages((prev) =>
        prev.map((m) =>
          m.id !== msgId
            ? m
            : {
                ...m,
                edits: (m.edits ?? []).map((ed) => (ed.id === edit.id ? { ...ed, resultNote: errText } : ed)),
              },
        ),
      );
    } finally {
      setBusy(false);
    }
  };

  const rejectPendingEdit = (msgId: string, editId: string) => {
    setMessages((prev) =>
      prev.map((m) =>
        m.id !== msgId
          ? m
          : {
              ...m,
              edits: (m.edits ?? []).map((e) => (e.id === editId ? { ...e, status: "rejected" } : e)),
            },
      ),
    );
  };

  const runPendingCommand = async (msgId: string, cmd: PendingCommand) => {
    setBusy(true);
    try {
      const r = await fetch("/api/ai/run-command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command: cmd.command }),
      });
      const body = await r.json().catch(() => ({ detail: r.statusText }));
      if (!r.ok) throw new Error(body.detail || r.statusText);
      const combined = [body.stdout, body.stderr].filter(Boolean).join("\n").trim() || "(no output)";
      setMessages((prev) =>
        prev.map((m) =>
          m.id !== msgId
            ? m
            : {
                ...m,
                commands: (m.commands ?? []).map((c) =>
                  c.id === cmd.id ? { ...c, status: "ran", exitCode: body.exit_code, output: combined } : c,
                ),
              },
        ),
      );
    } catch (e) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id !== msgId
            ? m
            : {
                ...m,
                commands: (m.commands ?? []).map((c) =>
                  c.id === cmd.id ? { ...c, status: "ran", exitCode: 1, output: String(e) } : c,
                ),
              },
        ),
      );
    } finally {
      setBusy(false);
    }
  };

  const runLocalCliPrompt = async () => {
    const text = input.trim();
    if (!text || busy || !hasProject) return;
    setBusy(true);
    setCliOutput(null);
    try {
      const r = await fetch("/api/ai/cli-run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          preset: settings.cliPreset,
          prompt: text,
          custom_cmd: settings.customCliCmd,
        }),
      });
      const body = await r.json().catch(() => ({ detail: r.statusText }));
      if (!r.ok) throw new Error(body.detail || r.statusText);
      setCliOutput({
        command: body.command ?? settings.cliPreset,
        exit_code: body.exit_code ?? 0,
        stdout: body.stdout ?? "",
        stderr: body.stderr ?? "",
      });
      setInput("");
      await onProjectUpdated();
    } catch (e) {
      setCliOutput({
        command: settings.cliPreset,
        exit_code: 1,
        stdout: "",
        stderr: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setBusy(false);
    }
  };

  const quickPrompts = [
    tr ? "Projedeki tüm hataları ve kırık API sözleşmelerini analiz et" : "Scan project diagnostics and broken API contracts",
    selectedNode
      ? tr
        ? `"${selectedNode.label}" düğümünün patlama yarıçapını ve ikizlerini kontrol et`
        : `Check blast radius & twins for "${selectedNode.label}"`
      : tr
        ? "Unutulan yapısal ikizleri bul ve nasıl birleştirileceğini öner"
        : "Find structural code twins and suggest how to consolidate",
    tr ? "En kritik hatayı düzelt ve justforcoder ile doğrula" : "Fix the top issue and verify with justforcoder",
  ];

  return (
    <aside className="ai-dock" aria-label={tr ? "AI Ajan ve CLI Paneli" : "AI Agent & CLI Panel"}>
      <div className="ai-dock-head">
        <div className="ai-dock-title">
          <IconSparkles />
          <span>{tr ? "AI Ajan & CLI" : "AI Agent & CLI"}</span>
          <span className="ai-model-tag mono">
            {settings.mode === "api" ? settings.model : settings.cliPreset}
          </span>
        </div>
        <div className="ai-dock-head-actions">
          <button
            type="button"
            className="icon-btn-sm"
            onClick={onOpenSettings}
            title={tr ? "AI / CLI Ayarları" : "AI / CLI Settings"}
          >
            <IconSettings />
          </button>
          <button
            type="button"
            className="icon-btn-sm"
            onClick={onHidePanel}
            title={tr ? "Paneli Gizle" : "Hide Panel"}
          >
            <IconClose />
          </button>
        </div>
      </div>

      <div className="subtabs compact ai-mode-tabs">
        <button
          type="button"
          className={settings.mode === "api" ? "on" : ""}
          onClick={() => onChangeSettings({ ...settings, mode: "api" })}
        >
          <IconSparkles /> {tr ? "BYOK API Ajanı" : "BYOK API Agent"}
        </button>
        <button
          type="button"
          className={settings.mode === "cli" ? "on" : ""}
          onClick={() => onChangeSettings({ ...settings, mode: "cli" })}
        >
          <IconTerminal /> {tr ? "Lokal CLI / MCP" : "Local CLI / MCP"}
        </button>
      </div>

      {settings.mode === "api" ? (
        <>
          <div className="ai-scroll" ref={scrollRef}>
            {messages.length === 0 ? (
              <div className="ai-empty">
                <p className="small muted">
                  {tr
                    ? "Kendi API anahtarınla çalışan ajan, justforcoder araçlarıyla (patlama yarıçapı, ikizler, canlı diagnostics, dosya okuma/yazma) kodu analiz eder, düzenler ve yeniden tarayarak doğrular."
                    : "Your BYOK agent uses justforcoder tools (blast radius, twins, live diagnostics, file read/write) to inspect, edit, and verify code."}
                </p>
                {!settings.apiKey.trim() && !settings.baseUrl.trim() && (
                  <button type="button" className="btn-secondary full" onClick={onOpenSettings}>
                    <IconSettings /> {tr ? "API Anahtarı / Ollama Ekle" : "Configure API Key / Ollama"}
                  </button>
                )}
                <div className="ai-starter-list">
                  {quickPrompts.map((q, i) => (
                    <button
                      key={i}
                      type="button"
                      className="ai-starter-btn"
                      onClick={() => void sendApiPrompt(q)}
                      disabled={busy || !hasProject || publicDemo}
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="ai-msg-list">
                {messages.map((m) => (
                  <div key={m.id} className={`ai-msg ai-msg-${m.role}`}>
                    {m.toolTrace && m.toolTrace.length > 0 && (
                      <div className="ai-tool-trace">
                        {m.toolTrace.map((tt, idx) => (
                          <span key={idx} className={tt.ok ? "ai-tool-pill ok" : "ai-tool-pill err"}>
                            {tt.summary}
                          </span>
                        ))}
                      </div>
                    )}
                    <div className="ai-msg-text">{m.content}</div>

                    {(m.edits ?? []).map((ed) => (
                      <div key={ed.id} className="ai-action-card">
                        <div className="ai-action-head">
                          <span className="mono">{ed.path}</span>
                          <button
                            type="button"
                            className="inline-btn"
                            onClick={() => onOpenEditor(ed.path, 1)}
                          >
                            {tr ? "Aç" : "Open"}
                          </button>
                        </div>
                        <p className="small muted">{ed.summary}</p>
                        <pre className="ai-diff-pre">{ed.diff}</pre>
                        {ed.status === "pending" ? (
                          <div className="ai-action-btns">
                            <button
                              type="button"
                              className="btn-primary sm"
                              disabled={busy}
                              onClick={() => void applyPendingEdit(m.id, ed)}
                            >
                              {tr ? "Uygula & Yeniden Analiz Et" : "Apply & Re-Analyze"}
                            </button>
                            <button
                              type="button"
                              className="btn-ghost sm"
                              disabled={busy}
                              onClick={() => rejectPendingEdit(m.id, ed.id)}
                            >
                              {tr ? "Reddet" : "Reject"}
                            </button>
                          </div>
                        ) : (
                          <div className="ai-action-status small">
                            {ed.status === "applied"
                              ? ed.resultNote || (tr ? "Uygulandı." : "Applied.")
                              : tr
                                ? "Reddedildi."
                                : "Rejected."}
                          </div>
                        )}
                      </div>
                    ))}

                    {(m.commands ?? []).map((cmd) => (
                      <div key={cmd.id} className="ai-action-card">
                        <div className="ai-action-head">
                          <span className="mono">$ {cmd.command}</span>
                        </div>
                        {cmd.reason && <p className="small muted">{cmd.reason}</p>}
                        {cmd.status === "pending" ? (
                          <div className="ai-action-btns">
                            <button
                              type="button"
                              className="btn-primary sm"
                              disabled={busy}
                              onClick={() => void runPendingCommand(m.id, cmd)}
                            >
                              {tr ? "Onayla ve Çalıştır" : "Approve & Run"}
                            </button>
                          </div>
                        ) : (
                          <pre className="ai-diff-pre">
                            {`exit ${cmd.exitCode ?? 0}\n${cmd.output ?? ""}`}
                          </pre>
                        )}
                      </div>
                    ))}
                  </div>
                ))}
                {busy && (
                  <div className="ai-msg ai-msg-assistant">
                    <span className="muted small">{tr ? "Ajan justforcoder araçlarını çalıştırıyor…" : "Agent running justforcoder tools…"}</span>
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="ai-composer">
            <textarea
              className="ai-input"
              rows={2}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={
                publicDemo
                  ? tr
                    ? "Public demo modunda kapalı"
                    : "Disabled in public demo"
                  : tr
                    ? "Kodu yaz, analiz et veya test iste… (Enter gönderir)"
                    : "Ask the agent to edit, analyze, or test… (Enter to send)"
              }
              disabled={busy || publicDemo}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void sendApiPrompt();
                }
              }}
            />
            <div className="ai-composer-bar">
              <span className="muted small">
                {settings.autoApply
                  ? tr
                    ? "Otomatik Uygula"
                    : "Auto-Apply"
                  : tr
                    ? "Onaylı Düzenleme"
                    : "Review & Apply"}
              </span>
              <div style={{ display: "flex", gap: 6 }}>
                {messages.length > 0 && (
                  <button type="button" className="inline-btn" onClick={() => setMessages([])} disabled={busy}>
                    {tr ? "Temizle" : "Clear"}
                  </button>
                )}
                <button
                  type="button"
                  className="btn-primary sm"
                  onClick={() => void sendApiPrompt()}
                  disabled={busy || !input.trim() || publicDemo}
                >
                  <IconSend /> {tr ? "Gönder" : "Send"}
                </button>
              </div>
            </div>
          </div>
        </>
      ) : (
        <div className="ai-scroll cli-mode" ref={scrollRef}>
          <div className="cli-block">
            <div className="cli-block-head">
              <b>{tr ? "Lokal CLI Ajanını Çalıştır" : "Run Local CLI Agent"}</b>
              <span className="mono muted">{settings.cliPreset}</span>
            </div>
            <p className="muted small">
              {tr
                ? "Bilgisayarında kurulu CLI ajanını (Claude Code, Codex, Gemini CLI, agy) aktif proje üzerinde çalıştırır ve bitince justforcoder analizini otomatik yeniler."
                : "Runs your locally installed CLI agent against the active project and automatically re-scans with justforcoder afterward."}
            </p>
            <textarea
              className="ai-input"
              rows={3}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={
                tr
                  ? "Lokal CLI ajanına görev yaz (örn. 'eksik endpointi düzelt ve testleri çalıştır')..."
                  : "Enter a task for your local CLI agent..."
              }
              disabled={busy || publicDemo || !hasProject}
            />
            <button
              type="button"
              className="btn-primary full"
              onClick={() => void runLocalCliPrompt()}
              disabled={busy || !input.trim() || publicDemo || !hasProject}
            >
              <IconTerminal /> {busy ? (tr ? "Çalıştırılıyor…" : "Running…") : tr ? "CLI'da Çalıştır & Yeniden Tara" : "Run in CLI & Rescan"}
            </button>

            {cliOutput && (
              <div className="ai-action-card">
                <div className="ai-action-head">
                  <span className="mono">{cliOutput.command}</span>
                  <span className={cliOutput.exit_code === 0 ? "sev-tag low" : "sev-tag high"}>
                    exit {cliOutput.exit_code}
                  </span>
                </div>
                <pre className="ai-diff-pre">
                  {[cliOutput.stdout, cliOutput.stderr].filter(Boolean).join("\n") || "(no output)"}
                </pre>
              </div>
            )}
          </div>

          <div className="cli-block">
            <div className="cli-block-head">
              <b>{tr ? "MCP Köprüsü (Tek Tıkla Bağla)" : "MCP Bridge (1-Click Connect)"}</b>
            </div>
            <p className="muted small">
              {tr
                ? "Kendi terminal/IDE ajanının justforcoder'ı doğrudan araç olarak kullanması için aşağıdaki komutu çalıştır:"
                : "Connect your external CLI or IDE agent to justforcoder's MCP tools:"}
            </p>
            {(cliInfo?.presets ?? []).map((p) => (
              <div key={p.id} className="cli-mcp-row">
                <div className="cli-mcp-top">
                  <span>
                    <b>{p.label}</b>{" "}
                    <em className={p.installed ? "cli-badge ok" : "cli-badge"}>
                      {p.installed ? (tr ? "kurulu" : "installed") : tr ? "bulunamadı" : "not found"}
                    </em>
                  </span>
                  <button
                    type="button"
                    className="inline-btn"
                    onClick={() => copyText(p.id, p.mcp_snippet)}
                  >
                    {copiedId === p.id ? (tr ? "Kopyalandı" : "Copied") : tr ? "Kopyala" : "Copy"}
                  </button>
                </div>
                <code className="cli-code">{p.mcp_snippet}</code>
              </div>
            ))}

            {cliInfo?.mcp_json && (
              <div className="cli-mcp-row">
                <div className="cli-mcp-top">
                  <b>VS Code / Cursor / Generic MCP JSON</b>
                  <button
                    type="button"
                    className="inline-btn"
                    onClick={() => copyText("mcp_json", cliInfo.mcp_json)}
                  >
                    {copiedId === "mcp_json" ? (tr ? "Kopyalandı" : "Copied") : tr ? "Kopyala" : "Copy"}
                  </button>
                </div>
                <pre className="ai-diff-pre">{cliInfo.mcp_json}</pre>
              </div>
            )}
          </div>
        </div>
      )}
    </aside>
  );
}
