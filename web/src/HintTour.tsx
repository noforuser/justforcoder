import { useState } from "react";
import { IconClose, IconEdit, IconImport, IconPalette, IconSparkles } from "./Icons";
import type { Locale } from "./types";

interface HintStep {
  title: string;
  body: string;
  badge: string;
  actionLabel?: string;
  actionId?: "import" | "settings-colors" | "settings-ai";
}

export function HintTour({
  locale,
  onAction,
  onClose,
}: {
  locale: Locale;
  onAction: (id: "import" | "settings-colors" | "settings-ai") => void;
  onClose: (dontShowAgain: boolean) => void;
}) {
  const tr = locale === "tr";
  const [step, setStep] = useState(0);

  const steps: HintStep[] = [
    {
      badge: tr ? "1 / 4 · Proje İçe Aktar" : "1 / 4 · Import Project",
      title: tr ? "Klasör, ZIP veya GitHub'dan Tek Tıkla Analiz" : "1-Click Folder, ZIP, or GitHub Analysis",
      body: tr
        ? "Python, TypeScript/JS, Rust, C#/Blazor, Dart/Flutter, Java, Go, PHP, C/C++, Ruby, Kotlin, Swift, Scala, Bash, SQL ve Prisma projelerini klasör adlarından bağımsız AST analiziyle haritala."
        : "Map Python, TypeScript/JS, Rust, C#/Blazor, Dart/Flutter, Java, Go, PHP, C/C++, Ruby, Kotlin, Swift, Scala, Bash, SQL & Prisma projects using folder-agnostic AST analysis.",
      actionLabel: tr ? "Proje İçe Aktar" : "Import Project",
      actionId: "import",
    },
    {
      badge: tr ? "2 / 4 · Anlık Renk Özelleştirme" : "2 / 4 · Instant Color Customization",
      title: tr ? "Sol Bardaki Renkli Yuvarlaklara Tıkla veya Sağ Tıkla" : "Click Colored Dots or Right-Click in Left Sidebar",
      body: tr
        ? "Sol paneldeki katman başlıklarının renkli yuvarlaklarına tıklayarak veya satıra sağ tıklayarak kategori rengini anında değiştirebilirsin. Tüm renk ve görünüm seçenekleri üstteki Ayarlar menüsünde de bulunur."
        : "Click any colored dot or right-click a category row in the left sidebar to change its color instantly. Full color & appearance controls also live in Settings.",
      actionLabel: tr ? "Renk Ayarlarını Aç" : "Open Color Settings",
      actionId: "settings-colors",
    },
    {
      badge: tr ? "3 / 4 · Patlama Simülatörü & Editör" : "3 / 4 · Blast Simulator & Code Editor",
      title: tr ? "Kırılma Dalgalarını Gör, Kodu Uygulama İçinde Düzelt" : "Trace Blast Waves & Fix Code In-App",
      body: tr
        ? "Bir veritabanı kolonu, .env değişkeni veya fonksiyon değiştiğinde hangi route ve UI bileşeninin kırılacağını tahmini hata koduyla gör; Kod Editörü sekmesinde düzenleyip Ctrl+S ile anında yeniden tara."
        : "See predicted compiler & runtime error codes across routes and UI components before editing, then fix files directly in Code Editor with Ctrl+S live rescan.",
    },
    {
      badge: tr ? "4 / 4 · Kendi AI Ajanını Bağla (BYOK)" : "4 / 4 · Connect Your Own AI Agent (BYOK)",
      title: tr ? "Ayarlar'dan AI API veya Lokal CLI Bağla" : "Attach Your AI API Key or Local CLI in Settings",
      body: tr
        ? "Ayarlar → AI Ajan & CLI bölümünden kendi OpenAI, Anthropic (Claude), Google Gemini, Ollama anahtarını veya lokal CLI ajanını (Claude Code, Codex, Gemini CLI, agy) açarsan en sağda yeni bir AI Ajan paneli belirir. Açmazsan arayüz sade kalır."
        : "Enable AI Agent & CLI in Settings with your own OpenAI, Anthropic (Claude), Google Gemini, Ollama key or local CLI (Claude Code, Codex, Gemini CLI, agy) to open the far-right AI dock. Leave it off to keep the layout clean.",
      actionLabel: tr ? "AI / CLI Ayarlarını Aç" : "Open AI / CLI Settings",
      actionId: "settings-ai",
    },
  ];

  const cur = steps[step];
  const icons = [<IconImport key="i" />, <IconPalette key="p" />, <IconEdit key="e" />, <IconSparkles key="s" />];
  const isLast = step === steps.length - 1;

  return (
    <div className="hint-tour-card" role="dialog" aria-label={tr ? "Tanıtım İpuçları" : "Feature Hints"}>
      <div className="hint-tour-top">
        <span className="hint-tour-badge">
          {icons[step]}
          <span>{cur.badge}</span>
        </span>
        <button
          type="button"
          className="icon-btn-sm"
          onClick={() => onClose(true)}
          title={tr ? "Kapat" : "Dismiss"}
          aria-label={tr ? "Kapat" : "Dismiss"}
        >
          <IconClose />
        </button>
      </div>

      <h4 className="hint-tour-title">{cur.title}</h4>
      <p className="hint-tour-body">{cur.body}</p>

      {cur.actionId && cur.actionLabel && (
        <button
          type="button"
          className="hint-tour-cta"
          onClick={() => {
            onClose(true);
            onAction(cur.actionId!);
          }}
        >
          {cur.actionLabel}
        </button>
      )}

      <div className="hint-tour-foot">
        <div className="hint-dots">
          {steps.map((_, idx) => (
            <button
              key={idx}
              type="button"
              className={idx === step ? "hint-dot on" : "hint-dot"}
              onClick={() => setStep(idx)}
              aria-label={`Step ${idx + 1}`}
            />
          ))}
        </div>
        <div className="hint-nav-btns">
          {step > 0 ? (
            <button type="button" className="btn-ghost sm" onClick={() => setStep((v) => v - 1)}>
              {tr ? "Geri" : "Back"}
            </button>
          ) : (
            <button type="button" className="btn-ghost sm" onClick={() => onClose(true)}>
              {tr ? "Atla" : "Skip"}
            </button>
          )}
          {isLast ? (
            <button type="button" className="btn-primary sm" onClick={() => onClose(true)}>
              {tr ? "Anladım" : "Got it"}
            </button>
          ) : (
            <button type="button" className="btn-primary sm" onClick={() => setStep((v) => v + 1)}>
              {tr ? "İleri" : "Next"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
