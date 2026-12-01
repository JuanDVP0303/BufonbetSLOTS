import { createContext, useContext, useEffect, useState, ReactNode } from "react";
import * as authApi from "../api/auth";
import { COOKIE_SESSION } from "../api/client";
import type { AuthUser } from "../api/auth";

interface AuthContextValue {
  user: AuthUser | null;
  token: string | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);
// Clave donde versiones anteriores guardaban el JWT: se borra al cargar (S12).
const LEGACY_TOKEN_KEY = "slot_token";

/**
 * Sesión de las cuentas. El JWT vive en una cookie HttpOnly que pone el backend al entrar:
 * JavaScript no lo ve (un XSS no se lo puede llevar). `token` es solo un marcador de
 * "hay sesión" (COOKIE_SESSION) para el código que ya lo pasaba a las llamadas.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  // Al cargar, pregunta a /auth/me si la cookie sigue siendo válida.
  useEffect(() => {
    let active = true;
    try {
      localStorage.removeItem(LEGACY_TOKEN_KEY);
    } catch {
      /* localStorage bloqueado: no hay nada que limpiar */
    }
    authApi
      .me()
      .then((m) => { if (active) setUser({ id: m.id, email: m.email, role: m.role }); })
      .catch(() => { if (active) setUser(null); })
      .finally(() => { if (active) setLoading(false); });
    return () => {
      active = false;
    };
  }, []);

  const login = async (email: string, password: string) => {
    const r = await authApi.login(email, password);
    setUser(r.user);
  };

  const register = async (email: string, password: string) => {
    const r = await authApi.register(email, password);
    setUser(r.user);
  };

  const logout = () => {
    setUser(null);
    authApi.logout().catch(() => undefined); // borra la cookie en el servidor
  };

  const token = user ? COOKIE_SESSION : null;
  return (
    <AuthContext.Provider value={{ user, token, loading, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth debe usarse dentro de <AuthProvider>.");
  return ctx;
}
