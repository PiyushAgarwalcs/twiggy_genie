export type ApiEvent = {
  type: string;
  data: unknown;
};

export type Diet = "veg" | "eggetarian" | "nonveg" | "jain";

export type TokenResponse = {
  token: string;
  kind: "web" | "mcp" | "eval" | "genie";
  expires_at: string;
};

export type UserProfile = {
  id: number;
  email: string;
  address: string | null;
  city: string | null;
  lat: number | null;
  lng: number | null;
  diet: Diet;
  allergens: string[];
  budget: string | number | null;
};

export type Options = {
  diets: Diet[];
  allergens: string[];
  cities: string[];
};

export type ProfileUpdate = {
  address: string;
  city: string;
  diet: Diet;
  allergens: string[];
  budget: string | null;
};

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
const TOKEN_KEY = "twiggy_genie_token";

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.sessionStorage.getItem(TOKEN_KEY);
}

export function saveToken(token: string): void {
  window.sessionStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  window.sessionStorage.removeItem(TOKEN_KEY);
}

function responseMessage(payload: unknown, fallback: string): string {
  if (
    typeof payload !== "object" ||
    payload === null ||
    !("detail" in payload)
  ) {
    return fallback;
  }
  const detail = payload.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail.flatMap((item: unknown) => {
      if (typeof item === "object" && item !== null && "msg" in item) {
        return [String(item.msg)];
      }
      return [];
    });
    if (messages.length > 0) return messages.join(" ");
  }
  return fallback;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body) headers.set("Content-Type", "application/json");
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
    cache: "no-store",
  });
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    throw new Error(
      responseMessage(payload, "The request could not be completed."),
    );
  }
  return payload as T;
}

export function signup(
  email: string,
  password: string,
): Promise<TokenResponse> {
  return request<TokenResponse>("/api/auth/signup", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export function login(email: string, password: string): Promise<TokenResponse> {
  return request<TokenResponse>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export function getOptions(): Promise<Options> {
  return request<Options>("/api/options");
}

export function getProfile(): Promise<UserProfile> {
  return request<UserProfile>("/api/users/me");
}

export function updateProfile(profile: ProfileUpdate): Promise<UserProfile> {
  return request<UserProfile>("/api/users/me", {
    method: "PATCH",
    body: JSON.stringify(profile),
  });
}

export function createMcpToken(): Promise<TokenResponse> {
  return request<TokenResponse>("/api/auth/tokens", { method: "POST" });
}
