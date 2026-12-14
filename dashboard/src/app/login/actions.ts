"use server";

import { redirect } from "next/navigation";
import { attemptLogin } from "@/lib/auth";

export type LoginState = { error?: string };

export async function loginAction(_prev: LoginState, form: FormData): Promise<LoginState> {
  const password = String(form.get("password") ?? "");
  if (!password) return { error: "Enter the password." };
  let result;
  try {
    result = await attemptLogin(password.slice(0, 200));
  } catch {
    return { error: "Could not reach the database. Try again in a minute." };
  }
  if ("error" in result) return { error: result.error };
  redirect("/");
}
