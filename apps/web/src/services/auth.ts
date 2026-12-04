import { getJson, postJson } from "@/lib/http";
import type { Me } from "@/types/auth";

export const fetchMe = () => getJson<Me>("/auth/me");
export const logout = () => postJson<undefined>("/auth/logout");
export const LOGIN_URL = "/auth/github/login";
