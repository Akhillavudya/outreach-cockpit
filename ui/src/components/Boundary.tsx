import { Component, type ErrorInfo, type ReactNode } from "react";
import { Button } from "@/components/ui/button";

/**
 * Catches a render failure and says what broke.
 *
 * Worth the file: React unmounts the whole tree on an uncaught error, so
 * without this a single bad field renders a black rectangle and you have to
 * open devtools to learn anything. Most likely cause in practice is the API
 * and this bundle disagreeing about a shape after a backend change.
 */
export class Boundary extends Component<
  { children: ReactNode },
  { error: Error | null }
> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("[cockpit] render failed", error, info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;

    return (
      <section className="max-w-2xl" role="alert">
        <h1 className="text-xl font-semibold tracking-tight">
          This page stopped rendering
        </h1>
        <p className="mt-1.5 text-dim">
          The rest of the app still works — pick another section from the left.
        </p>
        <pre className="mt-5 overflow-x-auto rounded-card border border-alarm/40 bg-surface px-4 py-3">
          <code className="font-mono text-[12px] text-alarm">
            {error.message}
          </code>
        </pre>
        <p className="mt-3 text-[13px] text-dim">
          If this followed a backend change, the built UI is stale. Rebuild it:
        </p>
        <pre className="mt-2 rounded-[4px] border border-line bg-base px-3 py-2.5">
          <code className="font-mono text-[12px]">cd ui &amp;&amp; npm run build</code>
        </pre>
        <Button
          className="mt-4"
          onClick={() => this.setState({ error: null })}
        >
          Try rendering again
        </Button>
      </section>
    );
  }
}
