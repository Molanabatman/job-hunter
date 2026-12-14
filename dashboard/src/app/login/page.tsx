import type { Metadata } from "next";
import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-sm flex-col justify-center gap-6 px-5">
      <h1 className="text-2xl font-semibold tracking-tight">Job Hunter</h1>
      <LoginForm />
    </main>
  );
}
