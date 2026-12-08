"use client";

import { FormEvent, useState } from "react";
import { ArrowUpRight, LockKeyhole, Mail, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { apiUrl } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const response = await fetch(apiUrl("/api/auth/login"), {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error ?? "Unable to sign in.");
      router.replace("/");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to sign in.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-layout">
      <section className="login-visual">
        <div className="brand brand-light"><span className="brand-mark">U</span> UBS</div>
        <div className="visual-copy">
          <span className="eyebrow"><Sparkles size={14} /> A clearer view of your business</span>
          <h1>Good business<br />starts with <em>clarity.</em></h1>
          <p>One calm place to manage customers, invoices, and the details that keep business moving.</p>
        </div>
        <div className="visual-foot"><span>BUILT FOR BETTER BUSINESS</span><span>01 — 03</span></div>
        <div className="visual-orbit orbit-one" /><div className="visual-orbit orbit-two" />
      </section>
      <section className="login-panel">
        <div className="login-top mobile-brand"><div className="brand"><span className="brand-mark">U</span> UBS</div></div>
        <div className="login-form-wrap">
          <div className="login-heading"><span className="eyebrow">WELCOME BACK</span><h2>Sign in to your<br />workspace</h2><p>Your next clear-headed workday starts here.</p></div>
          <form onSubmit={submit} className="login-form">
            <label>Email address<span className="input-wrap"><Mail size={17} /><input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" /></span></label>
            <label>Password<span className="input-wrap"><LockKeyhole size={17} /><input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Enter your password" /></span></label>
            {error && <div className="form-error">{error}</div>}
            <button className="button button-primary login-submit" disabled={busy}>{busy ? "Signing in..." : <>Sign in <ArrowUpRight size={17} /></>}</button>
          </form>
          <div className="login-note"><span className="secure-dot" /> Secure access for your team</div>
        </div>
        <div className="login-bottom">© {new Date().getFullYear()} UBS Billing <span>Privacy · Support</span></div>
      </section>
    </main>
  );
}
