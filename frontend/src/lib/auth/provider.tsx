import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import type { Session, User } from "@supabase/supabase-js";
import { getSupabaseClient } from "@/lib/supabase";
import { clearAuthUser, syncAuthUser } from "@/lib/studio";

export interface AuthState {
  session: Session | null;
  user: User | null;
  isPending: boolean;
}

const AuthContext = createContext<AuthState>({
  session: null,
  user: null,
  isPending: true,
});

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({
    session: null,
    user: null,
    isPending: true,
  });

  useEffect(() => {
    let active = true;
    let unsubscribe: (() => void) | undefined;

    try {
      const sb = getSupabaseClient();
      void sb.auth.getSession().then(({ data }) => {
        if (!active) return;
        const session = data.session ?? null;
        if (session?.user) {
          syncAuthUser(session.user);
        } else {
          clearAuthUser();
        }
        setState({ session, user: session?.user ?? null, isPending: false });
      });

      const { data: sub } = sb.auth.onAuthStateChange((_event, session) => {
        if (!active) return;
        if (session?.user) {
          syncAuthUser(session.user);
        } else {
          clearAuthUser();
        }
        setState({ session, user: session?.user ?? null, isPending: false });
      });
      unsubscribe = () => sub.subscription.unsubscribe();
    } catch {
      if (active) {
        setState({ session: null, user: null, isPending: false });
      }
    }

    return () => {
      active = false;
      unsubscribe?.();
    };
  }, []);

  return <AuthContext.Provider value={state}>{children}</AuthContext.Provider>;
}

export function useAuthContext(): AuthState {
  return useContext(AuthContext);
}
