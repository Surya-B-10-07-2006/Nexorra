import type { Session, User } from "@supabase/supabase-js";
import { useAuthContext } from "./provider";

export interface CurrentUserState {
  user: User | null;
  session: Session | null;
  isPending: boolean;
}

export function useCurrentUserState(): CurrentUserState {
  return useAuthContext();
}

export function useCurrentUser(): User | null {
  return useAuthContext().user;
}
