import { useTheme } from "@/lib/useTheme";

/**
 * Dark or light, one button.
 *
 * A toggle rather than a three-way with "system": the OS is already followed
 * until you touch this, so the third state exists without needing a control
 * for it. The icon shows what you will GET, not what you are in - a sun means
 * "go light" - and the label says so in words for anyone who cannot see it.
 */
export function ThemeToggle() {
  const { theme, toggle } = useTheme();
  const next = theme === "dark" ? "light" : "dark";

  return (
    <button
      type="button"
      onClick={toggle}
      title={`Switch to ${next} theme`}
      aria-label={`Switch to ${next} theme`}
      className="inline-flex size-11 shrink-0 items-center justify-center rounded-[4px]
                 border border-transparent text-faint transition duration-150 ease-out
                 hover:border-line hover:bg-raised hover:text-ink active:scale-[0.97]"
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden
        className="size-4"
      >
        {theme === "dark" ? (
          <>
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
          </>
        ) : (
          <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
        )}
      </svg>
    </button>
  );
}
