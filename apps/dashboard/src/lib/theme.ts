import { useEffect, useSyncExternalStore } from "react";

export type ThemePreference = "system" | "light" | "dark";
export type ResolvedTheme = "light" | "dark";

const STORAGE_KEY = "beta-leonis.theme";
// Key used before the rename; read once so the saved choice is kept.
const LEGACY_STORAGE_KEY = "jarvis.theme";
const CHANGE_EVENT = "beta-leonis-theme-change";
const media = () => window.matchMedia("(prefers-color-scheme: light)");

export function getPreference(): ThemePreference {
  try {
    const value = localStorage.getItem(STORAGE_KEY) ?? localStorage.getItem(LEGACY_STORAGE_KEY);
    if (value === "light" || value === "dark" || value === "system") return value;
  } catch {
    /* storage unavailable */
  }
  return "system";
}

export function resolveTheme(preference: ThemePreference): ResolvedTheme {
  if (preference === "system") return media().matches ? "light" : "dark";
  return preference;
}

export function applyTheme(preference: ThemePreference = getPreference()) {
  document.documentElement.dataset.theme = resolveTheme(preference);
}

export function setPreference(preference: ThemePreference) {
  try {
    localStorage.setItem(STORAGE_KEY, preference);
  } catch {
    /* storage unavailable: still apply for this page */
  }
  applyTheme(preference);
  window.dispatchEvent(new Event(CHANGE_EVENT));
}

function subscribe(callback: () => void) {
  const query = media();
  const onSystem = () => {
    applyTheme();
    callback();
  };
  window.addEventListener(CHANGE_EVENT, callback);
  window.addEventListener("storage", onSystem);
  query.addEventListener("change", onSystem);
  return () => {
    window.removeEventListener(CHANGE_EVENT, callback);
    window.removeEventListener("storage", onSystem);
    query.removeEventListener("change", onSystem);
  };
}

const snapshot = () => `${getPreference()}:${resolveTheme(getPreference())}`;

export function useTheme() {
  const value = useSyncExternalStore(subscribe, snapshot, () => "system:dark");
  const [preference, resolved] = value.split(":") as [ThemePreference, ResolvedTheme];
  useEffect(() => {
    applyTheme(preference);
  }, [preference, resolved]);
  return { preference, resolved, setPreference };
}

export const TERMINAL_THEMES = {
  dark: {
    background: "#0a0f1c",
    foreground: "#dbe4f3",
    cursor: "#9ec5ff",
    cursorAccent: "#0a0f1c",
    selectionBackground: "#2a4a7a",
  },
  light: {
    background: "#fbfcfe",
    foreground: "#1c2638",
    cursor: "#2d5ba8",
    cursorAccent: "#fbfcfe",
    selectionBackground: "#c6d8f7",
    black: "#1c2638",
    red: "#b42318",
    green: "#1a7f52",
    yellow: "#8a6100",
    blue: "#2d5ba8",
    magenta: "#8e3fb0",
    cyan: "#0e7490",
    white: "#5b6b84",
    brightBlack: "#5b6b84",
    brightRed: "#c4321f",
    brightGreen: "#1f8f5d",
    brightYellow: "#9a6b00",
    brightBlue: "#3668bd",
    brightMagenta: "#9b4cc0",
    brightCyan: "#11809e",
    brightWhite: "#2a3851",
  },
} as const;
