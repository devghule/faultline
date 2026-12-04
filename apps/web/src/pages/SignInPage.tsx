import { LOGIN_URL } from "@/services/auth";

export function SignInPage() {
  return (
    <main className="signin">
      <h1>Faultline</h1>
      <p>Incident triage copilot. Sign in to see incidents.</p>
      <a className="button" href={LOGIN_URL}>
        Sign in with GitHub
      </a>
    </main>
  );
}
