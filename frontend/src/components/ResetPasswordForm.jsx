import { useState } from "react";
import { supabase } from "../supabaseClient";

function ResetPasswordForm({ onDone }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setLoading(true);
    const { error } = await supabase.auth.updateUser({ password });
    setLoading(false);
    if (error) {
      setError(error.message);
    } else {
      onDone();
    }
  }

  return (
    <div className="auth-card reveal-card" style={{ "--delay": "0ms" }}>
      <p className="landing-kicker">DWF Compliance Analyzer</p>
      <h2 className="auth-title">Set a new password</h2>
      <form onSubmit={handleSubmit} className="auth-form">
        <label htmlFor="new-password">New password</label>
        <input
          id="new-password"
          className="search"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
          minLength={6}
        />
        {error ? <p className="auth-message auth-message-error">{error}</p> : null}
        <button type="submit" className="button auth-submit" disabled={loading}>
          {loading ? "..." : "Update password"}
        </button>
      </form>
    </div>
  );
}

export default ResetPasswordForm;