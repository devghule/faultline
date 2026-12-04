export interface User {
  login: string;
  name: string | null;
  avatar_url: string | null;
}

export interface Me {
  user: User;
  auth_mode: "github" | "disabled";
}
