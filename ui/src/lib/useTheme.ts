import { useCallback, useEffect, useState } from "react";

export type Theme = "dark" | "light";

const KEY = "cockpit-theme";

/**
 * Which theme is on, and how to change it.
 *
 * The attribute on <html> is the single source of truth, not this hook's
 * state - `index.html` sets it in a blocking script before the first paint,
 * so a reload never flashes the wrong ground. React reads it, and writing
 * goes back out to the same attribute.
 *
 * No provider: the toggle in the header is the only consumer, and a context
 * for one reader is a layer that earns nothing.
 */
export function useTheme() {
  const [theme, setThemeState] = useState<Theme>(read);

  const setTheme = useCallback((next: Theme) => {
    document.documentElement.setAttribute("data-theme", next);
    try {
      localStorage.setItem(KEY, next);
    } catch {
      // Private mode, or storage full. The theme still applies for this
      // session; only remembering it is lost, which is not worth a message.
    }
    setThemeState(next);
  }, []);

  // Follow the OS only while the user has expressed no preference of their
  // own. Once they pick, their pick stands - including when it agrees with
  // the OS today and stops agreeing tomorrow.
  useEffect(() => {
    let stored: string | null = null;
    try {
      stored = localStorage.getItem(KEY);
    } catch {
      /* see above */
    }
    if (stored === "dark" || stored === "light") return;

    const mq = window.matchMedia("(prefers-color-scheme: light)");
    const onChange = (e: MediaQueryListEvent) => {
      const next: Theme = e.matches ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      setThemeState(next);
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [theme]);

  const toggle = useCallback(
    () => setTheme(theme === "dark" ? "light" : "dark"),
    [theme, setTheme],
  );

  return { theme, setTheme, toggle };
}

function read(): Theme {
  return document.documentElement.getAttribute("data-theme") === "light"
    ? "light"
    : "dark";
}
