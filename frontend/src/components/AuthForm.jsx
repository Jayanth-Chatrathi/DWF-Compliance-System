import { useState } from "react";
import { supabase } from "../supabaseClient";
import { useLanguage } from "../i18n/LanguageContext";

// Client-side checklist for immediate feedback. The authoritative enforcement
// still has to live in Supabase's own project settings (Authentication > Sign In /
// Providers > Password Requirements in the dashboard) since Supabase Auth issues
// the account directly - our own backend never sees the password, so it cannot
// enforce anything server-side. Keep this list in sync with whatever is
// configured there.
const PASSWORD_RULES = [
  { key: "length", labelKey: "auth.passwordRuleLength", test: (pw) => pw.length >= 8 },
  { key: "upper",  labelKey: "auth.passwordRuleUpper",   test: (pw) => /[A-Z]/.test(pw) },
  { key: "lower",  labelKey: "auth.passwordRuleLower",   test: (pw) => /[a-z]/.test(pw) },
  { key: "number", labelKey: "auth.passwordRuleNumber",  test: (pw) => /[0-9]/.test(pw) },
  { key: "symbol", labelKey: "auth.passwordRuleSymbol",  test: (pw) => /[^A-Za-z0-9]/.test(pw) },
];

function passwordMeetsAllRules(password) {
  return PASSWORD_RULES.every((rule) => rule.test(password));
}

function AuthForm() {
  const { t } = useLanguage();
  const [mode, setMode] = useState("sign_in"); // "sign_in" | "sign_up"
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);
  const [showForgotPassword, setShowForgotPassword] = useState(false);

  function switchMode(nextMode) {
    setMode(nextMode);
    setError("");
    setNotice("");
  }

async function handleForgotPassword(e) {
    e.preventDefault();
    setError("");
    setNotice("");
    setLoading(true);

    const { error } = await supabase.auth.resetPasswordForEmail(email, {
      redirectTo: window.location.origin,
    });

    setLoading(false);
    if (error) {
      setError(error.message);
    } else {
      setNotice(t("auth.resetEmailSent"));
    }
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setNotice("");

    if (mode === "sign_up") {
      if (!firstName.trim()) {
        setError(t("auth.firstNameRequired"));
        return;
      }
      if (password !== confirmPassword) {
        setError(t("auth.passwordsDontMatch"));
        return;
      }
      if (!passwordMeetsAllRules(password)) {
        setError(t("auth.passwordRequirementsUnmet"));
        return;
      }
    }

    setLoading(true);

    if (mode === "sign_up") {
      const { data, error } = await supabase.auth.signUp({
        email,
        password,
        options: {
          data: {
            first_name: firstName.trim(),
            last_name: lastName.trim(),
            full_name: [firstName.trim(), lastName.trim()].filter(Boolean).join(" "),
          },
        },
      });
      setLoading(false);
      if (error) {
        setError(error.message);
      } else if (!data.session) {
        setNotice(t("auth.accountCreated"));
      }
      return;
    }

    const { error } = await supabase.auth.signInWithPassword({ email, password });
    setLoading(false);
    if (error) setError(error.message);
  }

  return (
    <div className="auth-card reveal-card" style={{ "--delay": "0ms" }}>
      <p className="landing-kicker">{t("auth.appName")}</p>
      <h2 className="auth-title">{t("auth.welcome")}</h2>

      <div className="auth-tabs" role="tablist" aria-label={t("auth.modeAria")}>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "sign_in"}
          className={`auth-tab ${mode === "sign_in" ? "auth-tab-active" : ""}`}
          onClick={() => switchMode("sign_in")}
        >
          {t("auth.signIn")}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "sign_up"}
          className={`auth-tab ${mode === "sign_up" ? "auth-tab-active" : ""}`}
          onClick={() => switchMode("sign_up")}
        >
          {t("auth.signUp")}
        </button>
      </div>

      {showForgotPassword ? (
        <form onSubmit={handleForgotPassword} className="auth-form">
          <label htmlFor="auth-email-forgot">{t("auth.email")}</label>
          <input
            id="auth-email-forgot"
            className="search"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoComplete="email"
            required
          />

          {error ? <p className="auth-message auth-message-error">{error}</p> : null}
          {notice ? <p className="auth-message auth-message-ok">{notice}</p> : null}

          <button type="submit" className="button auth-submit" disabled={loading}>
            {loading ? "..." : t("auth.sendResetLink")}
          </button>
          <button
            type="button"
            onClick={() => { setShowForgotPassword(false); setError(""); setNotice(""); }}
            style={{
              background: "none",
              border: "none",
              color: "var(--muted)",
              fontSize: "0.82rem",
              cursor: "pointer",
              marginTop: "8px",
              textDecoration: "underline",
            }}
          >
            {t("auth.backToSignIn")}
          </button>
        </form>
      ) : (
      <form onSubmit={handleSubmit} className="auth-form">
        {mode === "sign_up" && (
          <div className="auth-name-row">
            <div>
              <label htmlFor="auth-first-name">{t("auth.firstName")}</label>
              <input
                id="auth-first-name"
                className="search"
                type="text"
                value={firstName}
                onChange={(e) => setFirstName(e.target.value)}
                autoComplete="given-name"
                required
                style={{ marginBottom: 0 }}
              />
            </div>
            <div>
              <label htmlFor="auth-last-name">{t("auth.lastName")} <span className="muted">{t("auth.optional")}</span></label>
              <input
                id="auth-last-name"
                className="search"
                type="text"
                value={lastName}
                onChange={(e) => setLastName(e.target.value)}
                autoComplete="family-name"
                style={{ marginBottom: 0 }}
              />
            </div>
          </div>
        )}

        <label htmlFor="auth-email">{t("auth.email")}</label>
        <input
          id="auth-email"
          className="search"
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          autoComplete="email"
          required
        />

        <label htmlFor="auth-password">{t("auth.password")}</label>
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
{mode === "sign_in" && (
          <button
            type="button"
            onClick={() => { setShowForgotPassword(true); setError(""); setNotice(""); }}
            style={{
              background: "none",
              border: "none",
              color: "var(--muted)",
              fontSize: "0.78rem",
              textAlign: "end",
              cursor: "pointer",
              padding: "2px 0",
              textDecoration: "underline",
            }}
          >
            {t("auth.forgotPassword")}
          </button>
        )}

        {mode === "sign_up" && (
          <>
            <label htmlFor="auth-confirm-password">{t("auth.confirmPassword")}</label>
            <input
              id="auth-confirm-password"
              className="search"
              type="password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              autoComplete="new-password"
              required
              minLength={6}
            />

            <ul className="password-rules">
              {PASSWORD_RULES.map((rule) => {
                const met = rule.test(password);
                return (
                  <li key={rule.key} className={met ? "password-rule-met" : "password-rule-unmet"}>
                    <span aria-hidden="true">{met ? "✓" : "○"}</span> {t(rule.labelKey)}
                  </li>
                );
              })}
            </ul>
          </>
        )}

        {error ? <p className="auth-message auth-message-error">{error}</p> : null}
        {notice ? <p className="auth-message auth-message-ok">{notice}</p> : null}

        <button type="submit" className="button auth-submit" disabled={loading}>
          {loading ? "..." : mode === "sign_up" ? t("auth.createAccount") : t("auth.signIn")}
        </button>
      </form>
      )}
    </div>
  );
}

export default AuthForm;
