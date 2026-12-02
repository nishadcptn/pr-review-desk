import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { ApiError, SIGNED_OUT_EVENT, api, type AuthConfig, type Me, type Permission } from "./api";

interface Session {
  me: Me;
  reload: () => Promise<void>;
  /** The project the dashboard is showing, or null for all projects you can see. */
  projectId: number | null;
  setProjectId: (id: number | null) => void;
  /** Whether you have a permission in a project, or in any project when none is given. */
  can: (permission: Permission, projectId?: number | null) => boolean;
}

const SessionContext = createContext<Session | null>(null);
const PROJECT_KEY = "prr.project";

function savedProject(): number | null {
  try {
    const v = localStorage.getItem(PROJECT_KEY);
    return v ? Number(v) : null;
  } catch {
    return null;
  }
}

type State =
  | { kind: "loading" }
  | { kind: "signed-out"; config: AuthConfig }
  | { kind: "error"; message: string }
  | { kind: "ready"; me: Me };

/** Loads who you are. Renders `signedOut` when login is on and you aren't signed in. */
export function SessionProvider({ children, signedOut }: { children: ReactNode; signedOut: (config: AuthConfig) => ReactNode }) {
  const [state, setState] = useState<State>({ kind: "loading" });
  const [projectId, setProject] = useState<number | null>(savedProject);

  const load = useCallback(async () => {
    try {
      setState({ kind: "ready", me: await api<Me>("/me") });
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        try {
          setState({ kind: "signed-out", config: await api<AuthConfig>("/auth/config") });
        } catch (err) {
          setState({ kind: "error", message: (err as Error).message });
        }
      } else {
        setState({ kind: "error", message: (e as Error).message });
      }
    }
  }, []);

  useEffect(() => {
    load();
    const onSignedOut = () => load();
    window.addEventListener(SIGNED_OUT_EVENT, onSignedOut);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, onSignedOut);
  }, [load]);

  const setProjectId = useCallback((id: number | null) => {
    setProject(id);
    try {
      if (id == null) localStorage.removeItem(PROJECT_KEY);
      else localStorage.setItem(PROJECT_KEY, String(id));
    } catch {
      /* storage unavailable */
    }
  }, []);

  if (state.kind === "loading") return null;
  if (state.kind === "signed-out") return <>{signedOut(state.config)}</>;
  if (state.kind === "error") {
    return <div className="p-8 text-sm text-high">Couldn't load the dashboard: {state.message}</div>;
  }

  const me = state.me;
  // Forget a selected project you can no longer see.
  const selected = projectId != null && me.projects.some((p) => p.id === projectId) ? projectId : null;
  const can = (permission: Permission, id: number | null = null) =>
    id == null ? me.projects.some((p) => p.permissions.includes(permission)) : !!me.projects.find((p) => p.id === id)?.permissions.includes(permission);

  return <SessionContext.Provider value={{ me, reload: load, projectId: selected, setProjectId, can }}>{children}</SessionContext.Provider>;
}

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession outside SessionProvider");
  return session;
}
