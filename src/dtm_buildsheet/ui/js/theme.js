(function () {
  "use strict";

  const STORAGE_KEY = "dtm_builder_theme";
  const root = document.documentElement;
  const systemQuery = typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-color-scheme: dark)")
    : null;

  function validMode(value) {
    return value === "dark" || value === "light" || value === "system" ? value : "";
  }

  function serverMode() {
    return validMode(root.dataset.theme);
  }

  function browserMode() {
    try {
      return validMode(window.localStorage.getItem(STORAGE_KEY));
    } catch (_) {
      return "";
    }
  }

  function resolvedTheme(mode) {
    if (mode === "system") return systemQuery?.matches ? "dark" : "light";
    return mode === "dark" ? "dark" : "light";
  }

  function persistMode(mode) {
    fetch("/api/ui-preferences/theme", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ theme: mode }),
      cache: "no-store",
    }).catch(() => {
      // localStorage remains a session-level fallback when the local app
      // server is shutting down or its preference file cannot be written.
    });
  }

  function updateSelector(mode, theme) {
    document.querySelectorAll("[data-theme-mode]").forEach(button => {
      const selected = button.dataset.themeMode === mode;
      button.setAttribute("aria-checked", String(selected));
      button.tabIndex = selected ? 0 : -1;
    });
    const icon = document.getElementById("connection-theme-icon");
    if (icon) icon.textContent = mode === "system" ? "◐" : theme === "dark" ? "☾" : "☀";
    const detail = document.getElementById("connection-theme-detail");
    if (detail) {
      detail.textContent = mode === "system"
        ? `Following system appearance · ${theme === "dark" ? "dark" : "light"} right now`
        : `${theme === "dark" ? "Dark" : "Light"} mode is active`;
    }
  }

  function applyMode(mode, persist) {
    const nextMode = validMode(mode) || "system";
    const theme = resolvedTheme(nextMode);
    root.dataset.themeMode = nextMode;
    root.dataset.theme = theme;
    root.style.colorScheme = theme;
    if (persist) {
      try {
        window.localStorage.setItem(STORAGE_KEY, nextMode);
      } catch (_) {
        // A locked-down WebView may reject local storage. The active session
        // still gets the selected theme.
      }
      persistMode(nextMode);
    }
    updateSelector(nextMode, theme);
    window.dispatchEvent(new CustomEvent("dtm-theme-change", {
      detail: { theme, mode: nextMode },
    }));
  }

  // Loaded before the stylesheets so a saved dark/system preference is
  // resolved before the first painted frame.
  const initialServerMode = serverMode();
  const initialBrowserMode = browserMode();
  applyMode(initialServerMode || initialBrowserMode || "system", false);

  window.DTMTheme = {
    current: () => root.dataset.theme || "light",
    mode: () => root.dataset.themeMode || "system",
    set: (mode) => applyMode(mode, true),
  };

  window.addEventListener("DOMContentLoaded", () => {
    updateSelector(root.dataset.themeMode || "system", root.dataset.theme || "light");
    if (!initialServerMode && initialBrowserMode) persistMode(initialBrowserMode);
    document.querySelectorAll("[data-theme-mode]").forEach(button => {
      button.addEventListener("click", () => applyMode(button.dataset.themeMode, true));
    });
  });

  const systemChanged = () => {
    if ((root.dataset.themeMode || "system") === "system") applyMode("system", false);
  };
  if (typeof systemQuery?.addEventListener === "function") {
    systemQuery.addEventListener("change", systemChanged);
  } else if (typeof systemQuery?.addListener === "function") {
    systemQuery.addListener(systemChanged);
  }
})();
