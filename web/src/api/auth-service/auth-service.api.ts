import { AgentServerClient } from "@nexus/client/clients";
import { clearCsrfToken, HttpError, setCsrfToken } from "@nexus/client";
import { getAgentServerClientOptions } from "../agent-server-client-options";

export interface SessionUser {
  id: number;
  username: string;
  email: string;
  email_verified?: boolean;
  /** True for a platform administrator, who may write the global scope. */
  is_superuser?: boolean;
}

export interface SignUpInput {
  name: string;
  username: string;
  email: string;
  password: string;
}

interface CheckAuthResponse {
  authenticated: boolean;
  user?: SessionUser;
}

const client = () => new AgentServerClient(getAgentServerClientOptions());

const asStatus = (error: unknown): number | null =>
  error instanceof HttpError ? error.status : null;

/**
 * The accounts API of Nexus: a session cookie plus a CSRF token for every request that is not a read.
 */
class AuthService {
  /** The signed-in account, or null; re-reads the CSRF token the session cookie belongs to. */
  static async currentUser(): Promise<SessionUser | null> {
    let status: CheckAuthResponse;
    try {
      status = await client().get<CheckAuthResponse>("/api/v1/auth/check-auth");
    } catch (error) {
      if (asStatus(error) !== 401) throw error;
      clearCsrfToken();
      return null;
    }
    if (!status.authenticated || !status.user) {
      clearCsrfToken();
      return null;
    }
    // The login response also sets the token in a readable cookie, so a page load only asks the
    // (rate-limited) refresh route when that cookie is missing.
    const cookieToken = document.cookie
      .split("; ")
      .find((entry) => entry.startsWith("csrf_token="))
      ?.slice("csrf_token=".length);
    if (cookieToken) {
      setCsrfToken(decodeURIComponent(cookieToken));
      return status.user;
    }
    try {
      const refreshed = await client().post<{ csrf_token?: string }>(
        "/api/v1/auth/csrf/refresh",
      );
      setCsrfToken(refreshed.csrf_token);
    } catch (error) {
      if (asStatus(error) !== 401) throw error;
      clearCsrfToken();
      return null;
    }
    return status.user;
  }

  static async login(
    username: string,
    password: string,
    rememberMe = false,
    newPassword?: string,
  ): Promise<boolean> {
    const form = new FormData();
    form.set("username", username);
    form.set("password", password);
    if (newPassword) form.set("new_password", newPassword);
    if (rememberMe) form.set("remember_me", "true");
    const answer = await client().post<{
      csrf_token?: string;
      password_change_required?: boolean;
    }>("/api/v1/auth/login", form);
    if (answer.password_change_required) return false;
    setCsrfToken(answer.csrf_token);
    return true;
  }

  static async signUp(input: SignUpInput): Promise<void> {
    await client().post("/api/v1/users/", input);
  }

  static async requestPasswordReset(email: string): Promise<void> {
    await client().post("/api/v1/auth/password/reset-request", { email });
  }

  static async requestEmailVerification(email: string): Promise<void> {
    await client().post("/api/v1/auth/email/verify-request", { email });
  }

  static async requestEmailChange(
    newEmail: string,
    password: string,
  ): Promise<void> {
    await client().post("/api/v1/auth/email/change-request", {
      new_email: newEmail,
      password,
    });
  }

  static async confirmAccountLink(
    kind: "verify-email" | "confirm-email-change" | "reset-password",
    token: string,
    newPassword?: string,
  ): Promise<void> {
    const paths = {
      "verify-email": "email/verify-confirm",
      "confirm-email-change": "email/change-confirm",
      "reset-password": "password/reset-confirm",
    };
    await client().post(`/api/v1/auth/${paths[kind]}`, {
      token,
      ...(kind === "reset-password" ? { new_password: newPassword } : {}),
    });
  }

  static sessions() {
    return client().get<
      { id: string; current: boolean; last_activity: string }[]
    >("/api/v1/auth/sessions");
  }

  static revokeSession(id: string) {
    return client().delete(`/api/v1/auth/sessions/${encodeURIComponent(id)}`);
  }

  static changePassword(current_password: string, new_password: string) {
    return client().post("/api/v1/auth/change-password", {
      current_password,
      new_password,
    });
  }

  static async logout(): Promise<void> {
    try {
      await client().post("/api/v1/auth/logout");
    } catch (error) {
      if (asStatus(error) !== 401) throw error;
    }
    clearCsrfToken();
  }
}

export default AuthService;
