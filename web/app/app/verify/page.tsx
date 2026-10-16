"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { MailCheck } from "lucide-react";
import { api } from "../../../lib/api";

export default function VerifyEmailPage() {
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const router = useRouter();
  useEffect(() => {
    const value = new URLSearchParams(window.location.hash.slice(1)).get("token") || "";
    setToken(value);
    if (!value) setError("This link is incomplete. Return to sign in to request a new verification email.");
    // Keep bearer tokens out of browser referrers, server logs, and the address bar.
    window.history.replaceState(null, "", window.location.pathname);
  }, []);
  async function verify() {
    setBusy(true); setError("");
    try { await api.verifyEmail(token); router.replace("/app"); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Could not verify this link."); setBusy(false); }
  }
  return <main className="auth-page"><section className="auth-card">
    <a href="/" className="auth-back">← Repo Intelligence</a>
    <div className="verification-symbol"><MailCheck size={28} strokeWidth={1.5} /></div>
    <h1>Make it official.</h1><p>Confirm your email address to activate your account and open your workspace.</p>
    <div className="auth-form"><button type="button" disabled={!token || busy} onClick={verify}>{busy ? "Verifying…" : "Verify email & continue"}</button></div>
    {error && <p className="auth-error" role="alert">{error}</p>}
    <a href="/app" className="auth-back" style={{ marginTop: 24 }}>Back to sign in</a>
  </section></main>;
}
