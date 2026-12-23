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

export type CartLine = {
  dish_id: string;
  restaurant_id: string;
  name: string;
  quantity: number;
  unit_price: string;
  line_total: string;
  eta_minutes: number;
  eta_is_estimate: boolean;
};
export type CartData = {
  restaurant_id: string | null;
  items: CartLine[];
  total: string;
  eta_minutes: number | null;
  eta_is_estimate: boolean;
  request_limits: Record<string, unknown>;
  version: number;
};
export type OrderData = {
  id: number;
  status: string;
  total: string;
  created_at: string;
  eta_minutes?: number | null;
};
export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
  tool_trace?: Array<{ name: string; arguments?: unknown; result?: unknown }>;
};
export type ChatPreview = {
  items: CartLine[];
  total: string;
  eta_minutes: number;
  eta_is_estimate: boolean;
  expires_at: string;
  confirmation_id: string;
  required_flags: string[];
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

export function getCart(): Promise<CartData> {
  return request<CartData>("/api/cart");
}
export function getOrders(): Promise<OrderData[]> {
  return request<OrderData[]>("/api/orders");
}
export function getLatestConversation(): Promise<{
  conversation_id: number | null;
  messages: ChatMessage[];
}> {
  return request("/api/conversations/latest");
}

export async function streamChat(
  message: string,
  onEvent: (type: string, data: Record<string, unknown>) => void,
): Promise<void> {
  const token = getToken();
  if (!token) throw new Error("Please sign in to chat with Genie.");
  const response = await fetch(`${API_BASE_URL}/api/chat`, {
    method: "POST",
    headers: {
      Accept: "text/event-stream",
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ message }),
    cache: "no-store",
  });
  if (!response.ok || !response.body)
    throw new Error(`Chat request failed (${response.status}).`);
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value, { stream: !done }).replaceAll("\r\n", "\n");
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";
    for (const block of blocks) {
      const event =
        block
          .split("\n")
          .find((line) => line.startsWith("event: "))
          ?.slice(7) ?? "message";
      const dataLine = block
        .split("\n")
        .find((line) => line.startsWith("data: "))
        ?.slice(6);
      if (dataLine)
        onEvent(event, JSON.parse(dataLine) as Record<string, unknown>);
    }
    if (done) break;
  }
}

export async function streamOrderEvents(
  onEvent: (data: OrderData) => void,
  signal: AbortSignal,
): Promise<void> {
  const token = getToken();
  if (!token) throw new Error("Please sign in to view order updates.");
  const response = await fetch(`${API_BASE_URL}/api/orders/events`, {
    headers: { Accept: "text/event-stream", Authorization: `Bearer ${token}` },
    cache: "no-store",
    signal,
  });
  if (!response.ok || !response.body)
    throw new Error("Live order updates are unavailable.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (!signal.aborted) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value, { stream: !done }).replaceAll("\r\n", "\n");
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";
    for (const block of blocks) {
      const line = block.split("\n").find((row) => row.startsWith("data: "));
      if (line) onEvent(JSON.parse(line.slice(6)) as OrderData);
    }
    if (done) return;
  }
}
