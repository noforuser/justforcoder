import { useEffect, useRef } from "react";
import {
  CATEGORY_COLOR_KEYS,
  DEFAULT_CATEGORY_COLORS,
  t,
  type CategoryColorKey,
  type CategoryColors,
} from "./i18n";
import type { Locale } from "./types";

export const QUICK_PICKS: readonly string[] = [
  "#5299e5",
  "#2fb39f",
  "#53b365",
  "#d4a74a",
  "#d4845a",
  "#e5534b",
  "#d66ba8",
  "#9b7ede",
  "#4cc3d9",
  "#a3b84f",
];

/** Floating inline color picker anchored near a clicked swatch dot or right-clicked category row. */
export function QuickColorPopover({
  locale,
  colors,
  targetKey,
  x,
  y,
  onChange,
  onOpenSettingsColors,
  onClose,
}: {
  locale: Locale;
  colors: CategoryColors;
  targetKey: CategoryColorKey;
  x: number;
  y: number;
  onChange: (next: CategoryColors) => void;
  onOpenSettingsColors: () => void;
  onClose: () => void;
}) {
  const s = t(locale);
  const tr = locale === "tr";
  const ref = useRef<HTMLDivElement>(null);

  const names: Record<CategoryColorKey, string> = {
    frontend: s.catFrontend,
    route: s.catRoute,
    backend: s.catBackend,
    database: s.catDatabase,
    config: s.catConfig,
    twin: s.catTwin,
  };

  useEffect(() => {
    const onPointer = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  const set = (hex: string) => onChange({ ...colors, [targetKey]: hex.toLowerCase() });
  const isModified = colors[targetKey] !== DEFAULT_CATEGORY_COLORS[targetKey];

  // Clamp coordinates so popover never clips outside viewport
  const left = Math.max(12, Math.min(x, (typeof window !== "undefined" ? window.innerWidth : 1200) - 264));
  const top = Math.max(54, Math.min(y, (typeof window !== "undefined" ? window.innerHeight : 800) - 210));

  return (
    <div
      ref={ref}
      className="quick-color-popover"
      style={{ left, top }}
      role="dialog"
      aria-label={`${s.colorsCustomize}: ${names[targetKey]}`}
    >
      <div className="qcp-head">
        <span className="swatch" style={{ background: colors[targetKey] }} />
        <b>{names[targetKey]}</b>
        <span className="color-hex mono">{colors[targetKey]}</span>
      </div>

      <div className="color-picks">
        {QUICK_PICKS.map((hex) => (
          <button
            key={hex}
            type="button"
            className={colors[targetKey] === hex ? "color-pick on" : "color-pick"}
            style={{ background: hex }}
            onClick={() => set(hex)}
            title={hex}
            aria-label={`${names[targetKey]} ${hex}`}
            aria-pressed={colors[targetKey] === hex}
          />
        ))}
      </div>

      <div className="qcp-footer">
        <label className="qcp-custom-label">
          <input
            type="color"
            className="color-input"
            value={colors[targetKey]}
            onChange={(e) => set(e.target.value)}
            aria-label={names[targetKey]}
          />
          <span>{tr ? "Özel renk" : "Custom"}</span>
        </label>
        <div className="qcp-actions">
          {isModified && (
            <button
              type="button"
              className="inline-btn"
              onClick={() => set(DEFAULT_CATEGORY_COLORS[targetKey])}
            >
              {s.colorsReset}
            </button>
          )}
          <button
            type="button"
            className="inline-btn"
            onClick={() => {
              onClose();
              onOpenSettingsColors();
            }}
          >
            {tr ? "Tüm Ayarlar" : "All Settings"}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Reusable category color editor block rendered inside SettingsModal. */
export function CategoryColorEditor({
  locale,
  colors,
  focusKey,
  onChange,
}: {
  locale: Locale;
  colors: CategoryColors;
  focusKey: CategoryColorKey | null;
  onChange: (next: CategoryColors) => void;
}) {
  const s = t(locale);
  const focusRef = useRef<HTMLDivElement>(null);
  const names: Record<CategoryColorKey, string> = {
    frontend: s.catFrontend,
    route: s.catRoute,
    backend: s.catBackend,
    database: s.catDatabase,
    config: s.catConfig,
    twin: s.catTwin,
  };

  useEffect(() => {
    focusRef.current?.scrollIntoView({ block: "nearest" });
  }, [focusKey]);

  const set = (key: CategoryColorKey, value: string) => onChange({ ...colors, [key]: value.toLowerCase() });
  const modified = CATEGORY_COLOR_KEYS.some((k) => colors[k] !== DEFAULT_CATEGORY_COLORS[k]);

  return (
    <div className="settings-color-list">
      <p className="color-hint muted">{s.colorsHint}</p>
      {CATEGORY_COLOR_KEYS.map((key) => (
        <div
          key={key}
          ref={focusKey === key ? focusRef : undefined}
          className={focusKey === key ? "color-row focused" : "color-row"}
        >
          <div className="color-row-head">
            <input
              type="color"
              className="color-input"
              value={colors[key]}
              onChange={(e) => set(key, e.target.value)}
              aria-label={names[key]}
            />
            <span className="color-name">{names[key]}</span>
            {colors[key] !== DEFAULT_CATEGORY_COLORS[key] && (
              <button type="button" className="inline-btn" onClick={() => set(key, DEFAULT_CATEGORY_COLORS[key])}>
                {s.colorsReset}
              </button>
            )}
            <span className="color-hex mono">{colors[key]}</span>
          </div>
          <div className="color-picks">
            {QUICK_PICKS.map((hex) => (
              <button
                key={hex}
                type="button"
                className={colors[key] === hex ? "color-pick on" : "color-pick"}
                style={{ background: hex }}
                onClick={() => set(key, hex)}
                title={hex}
                aria-label={`${names[key]} ${hex}`}
                aria-pressed={colors[key] === hex}
              />
            ))}
          </div>
        </div>
      ))}

      <button
        type="button"
        className="btn-secondary full color-reset-all"
        onClick={() => onChange({ ...DEFAULT_CATEGORY_COLORS })}
        disabled={!modified}
      >
        {s.colorsResetAll}
      </button>
    </div>
  );
}
