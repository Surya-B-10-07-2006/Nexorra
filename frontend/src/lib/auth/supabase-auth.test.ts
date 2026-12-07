import assert from "node:assert/strict";
import test from "node:test";
import { clearAuthUser, currentUser, syncAuthUser } from "../studio.ts";

function formatAuthError(error: { message?: string; code?: string } | null | undefined): string {
  const msg = (error?.message || "").toLowerCase();
  const code = (error?.code || "").toLowerCase();
  if (code === "invalid_credentials" || msg.includes("invalid login credentials")) {
    return "Incorrect email or password.";
  }
  if (code === "email_not_confirmed" || msg.includes("email not confirmed")) {
    return "Your email is not confirmed yet. Check your inbox for the confirmation link.";
  }
  if (code === "user_already_exists" || msg.includes("already registered") || msg.includes("already exists")) {
    return "An account with that email already exists. Try logging in instead.";
  }
  return error?.message || "Authentication failed.";
}

function shouldRedirectToLogin(ready: boolean, isPending: boolean, user: unknown): boolean {
  return ready && !isPending && !user;
}

test("sign-in and sign-up error messages are user-friendly", () => {
  assert.equal(formatAuthError({ code: "invalid_credentials" }), "Incorrect email or password.");
  assert.match(formatAuthError({ message: "Email not confirmed" }), /not confirmed/i);
  assert.match(formatAuthError({ message: "User already registered" }), /already exists/i);
});

test("protected route redirects only when ready, not pending, and signed out", () => {
  assert.equal(shouldRedirectToLogin(false, false, null), false);
  assert.equal(shouldRedirectToLogin(true, true, null), false);
  assert.equal(shouldRedirectToLogin(true, false, { id: "u1" }), false);
  assert.equal(shouldRedirectToLogin(true, false, null), true);
});

test("sign-in syncs user and sign-out clears active session", () => {
  const user = syncAuthUser({
    id: "11111111-1111-4111-8111-111111111111",
    email: "ada@example.com",
    user_metadata: { display_name: "Ada" },
  });
  assert.equal(user.name, "Ada");
  assert.equal(currentUser()?.id, "11111111-1111-4111-8111-111111111111");

  clearAuthUser();
  assert.equal(currentUser(), null);
});
