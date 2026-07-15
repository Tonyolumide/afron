import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { authApi, type MeResponse } from "@/api/client";

interface AuthState {
  token: string | null;
  user: MeResponse | null;
  loading: boolean;
  login: (email: string, accessCode?: string, role?: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() =>
    localStorage.getItem("afron_token") || localStorage.getItem("bridge_token"),
  );
  const [user, setUser] = useState<MeResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      if (!token) {
        setUser(null);
        setLoading(false);
        return;
      }
      try {
        const me = await authApi.me();
        if (!cancelled) setUser(me);
      } catch {
        if (!cancelled) {
          localStorage.removeItem("afron_token");
          localStorage.removeItem("bridge_token");
          setToken(null);
          setUser(null);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [token]);

  const login = useCallback(
    async (email: string, accessCode?: string, role?: string) => {
      const res = await authApi.login({
        email,
        access_code: accessCode || undefined,
        role: role || "partner",
      });
      localStorage.setItem("afron_token", res.access_token);
      localStorage.removeItem("bridge_token");
      setToken(res.access_token);
      setUser({
        sub: res.email,
        email: res.email,
        role: res.role,
      });
    },
    [],
  );

  const logout = useCallback(() => {
    localStorage.removeItem("afron_token");
    localStorage.removeItem("bridge_token");
    setToken(null);
    setUser(null);
  }, []);

  const value = useMemo(
    () => ({ token, user, loading, login, logout }),
    [token, user, loading, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
