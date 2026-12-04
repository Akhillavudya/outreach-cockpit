import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { api, type Meta } from "@/lib/api";

type State = {
  meta: Meta | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
};

const MetaContext = createContext<State>({
  meta: null,
  error: null,
  loading: true,
  reload: () => {},
});

/**
 * Cities, categories and today's progress, fetched once for the whole app.
 * The rail and the header both need it, and a page that starts a run needs
 * to be able to say "reload" without every component refetching.
 */
export function MetaProvider({ children }: { children: ReactNode }) {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const reload = useCallback(() => {
    setLoading(true);
    api
      .meta()
      .then((m) => {
        setMeta(m);
        setError(null);
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(reload, [reload]);

  return (
    <MetaContext.Provider value={{ meta, error, loading, reload }}>
      {children}
    </MetaContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useMeta() {
  return useContext(MetaContext);
}
