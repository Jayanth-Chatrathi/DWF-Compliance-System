import { useState } from "react";
import { supabase } from "../supabaseClient";

function AuthForm() {
  const [mode, setMode] = useState("sign_in"); // "sign_in" | "sign_up"
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);

  function switchMode(nextMode) {
    setMode(nextMode);
    setError("");
    setNotice("");
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setNotice("");
    setLoading(true);

    if (mode === "sign_up") {
      const { data, error } = await supabase.auth.signUp({ email, password });
      setLoading(false);
      if (error) {
        setError(error.message);
      } else if (!data.session) {
        setNotice("Account created! Check your email to confirm before signing in.");
      }
      return;
    }

    const { error } = await supabase.auth.signInWithPassword({ email, password });
    setLoading(false);
    if (error) setError(error.message);
  }

  return (
    <div className="auth-card reveal-card" style={{ "--delay": "0ms" }}>
      <p className="landing-kicker">DWF Compliance Analyzer</p>
      <h2 className="auth-title">Welcome</h2>

      <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
        <button
          type="button"
          role="tab"
          aria-selected={mode === "sign_in"}
          className={`auth-tab ${mode === "sign_in" ? "auth-tab-active" : ""}`}
          onClick={() => switchMode("sign_in")}
        >
          Sign In
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "sign_up"}
          className={`auth-tab ${mode === "sign_up" ? "auth-tab-active" : ""}`}
          onClick={() => switchMode("sign_up")}
        >
          Sign Up
        </button>
      </div>

      <form onSubmit={handleSubmit} className="auth-form">
        <label htmlFor="auth-email">Email</label>
        <input
          id="auth-email"
          className="search"
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          autoComplete="email"
          required
        />

        <label htmlFor="auth-password">Password</label>
        <input
          id="auth-password"
          className="search"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete={mode === "sign_up" ? "new-password" : "current-password"}
          required
          minLength={6}
        />

        {error ? <p className="auth-message auth-message-error">{error}</p> : null}
        {notice ? <p className="auth-message auth-message-ok">{notice}</p> : null}

        <button type="submit" className="button auth-submit" disabled={loading}>
          {loading ? "..." : mode === "sign_up" ? "Create Account" : "Sign In"}
        </button>
      </form>
    </div>
  );
}

export default AuthForm;