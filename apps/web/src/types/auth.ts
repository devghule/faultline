export interface User {
  login: string;
  name: string | null;
  avatar_url: string | null;
}

export interface Me {
  user: User;
  auth_mode: "github" | "disabled";
  public_read?: boolean;
  demo_enabled?: boolean;
}

/** Visitors in public read-only mode (ADR 0011) see everything but cannot change anything. */
export const isGuest = (me: Me | undefined): boolean => me?.user.login === "guest";
