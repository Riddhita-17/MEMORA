import React from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useEffect, useMemo, useRef, useState } from "react";

import {
  BrowserRouter,
  Link,
  Navigate,
  Route,
  Routes,
  useLocation,
  useNavigate,
  useSearchParams,
} from "react-router-dom";

import {
  ReactFlow,
  ReactFlowProvider,
  Background,
  Controls,
  MiniMap,
  MarkerType,
  Handle,
  Position,
  useReactFlow,
} from "@xyflow/react";

import "@xyflow/react/dist/style.css";
import "./App.css";
import { apiRequest, apiStreamRequest, getApiBaseUrl, setUnauthorizedHandler } from "./api/client";
import {
  buildLiveGraphData,
  GRAPH_LAYOUT_METRICS,
} from "./utils/graphTransform";
import {
  extractTokenFromSearch,
  validateNewPasswordPair,
} from "./utils/authTokenUrl";


// ============================================================
// BRAND
// ============================================================

function Brand({ light = false }) {
  return (
    <Link to="/" className={`brand ${light ? "brand-light" : ""}`}>
      <span className="brand-mark">M</span>

      <span className="brand-copy">
        <span className="brand-name">MEMORA</span>
        <span className="brand-subtitle">
          Organizational Memory
        </span>
      </span>
    </Link>
  );
}

// ============================================================
// LANDING PAGE
// ============================================================

function Landing() {
  return (
    <div className="landing">
      <header className="landing-header">
        <Brand />

        <nav className="landing-nav">
          <a href="#features">Platform</a>
          <a href="#how-it-works">How it works</a>

          <Link className="nav-login" to="/login">
            Log in
          </Link>

          <Link
            className="button button-primary button-small"
            to="/signup"
          >
            Register company
          </Link>
        </nav>
      </header>

      <main>
        <section className="hero">
          <div className="hero-copy">
            <p className="eyebrow">
              ENTERPRISE KNOWLEDGE INTELLIGENCE
            </p>

            <h1>
              Your company's knowledge,{" "}
              <span>connected.</span>
            </h1>

            <p className="hero-description">
              MEMORA helps organizations retrieve knowledge from
              enterprise documents and understand the evidence
              behind each answer.
            </p>

            <div className="hero-actions">
              <Link
                to="/signup"
                className="button button-primary"
              >
                Get started <span>→</span>
              </Link>

              <Link
                to="/login"
                className="button button-secondary"
              >
                Company login
              </Link>
            </div>

            <p className="hero-footnote">
              Built for organizational knowledge and evidence-led
              decisions.
            </p>
          </div>

          <div className="hero-preview">
            <div className="preview-top">
              <Brand />
              <span className="preview-label">
                KNOWLEDGE ASSISTANT
              </span>
            </div>

            <div className="preview-content">
              <p className="eyebrow">ASK YOUR ORGANIZATION</p>

              <h2>Find answers in your documents.</h2>

              <p>
                Search indexed knowledge and review the supporting
                evidence retrieved by MEMORA.
              </p>

              <div className="preview-question">
                How should an enterprise upgrade be prepared?
                <span>→</span>
              </div>

              <div className="preview-answer">
                <span className="answer-rule" />

                <div>
                  <strong>Evidence-led answers</strong>
                  <p>
                    Review retrieved sources and verification status.
                  </p>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="feature-section" id="features">
          <div className="section-intro">
            <p className="eyebrow">THE MEMORA PLATFORM</p>

            <h2>
              Knowledge that works for your organization.
            </h2>

            <p>
              Bring enterprise knowledge together in one workspace.
            </p>
          </div>

          <div className="feature-grid">
            <article className="feature-card">
              <span className="feature-index">01</span>
              <h3>Knowledge retrieval</h3>
              <p>
                Search indexed documents using semantic retrieval
                and reranking.
              </p>
            </article>

            <article className="feature-card">
              <span className="feature-index">02</span>
              <h3>Evidence-backed answers</h3>
              <p>
                Review the sources returned alongside answers and
                their verification status.
              </p>
            </article>

            <article className="feature-card">
              <span className="feature-index">03</span>
              <h3>Connected knowledge</h3>
              <p>
                Build toward a connected organizational knowledge
                graph and shared workspace.
              </p>
            </article>
          </div>
        </section>

        <section className="how-section" id="how-it-works">
          <div>
            <p className="eyebrow">GET STARTED</p>
            <h2>A workspace for your company.</h2>
            <p>
              Register your organization, log in, and use the
              knowledge assistant.
            </p>
          </div>

          <Link
            to="/signup"
            className="button button-primary"
          >
            Create company account →
          </Link>
        </section>
      </main>

      <footer className="public-footer">
        <Brand />
        <span>
          Organizational memory, grounded in evidence.
        </span>
      </footer>
    </div>
  );
}

// ============================================================
// AUTHENTICATION LAYOUT
// ============================================================

function AuthLayout({
  title,
  description,
  children,
  footer,
}) {
  return (
    <main className="auth-page">
      <aside className="auth-aside">
        <Brand light />

        <div className="auth-aside-copy">
          <p className="eyebrow">
            MEMORA FOR ORGANIZATIONS
          </p>

          <h1>
            Make organizational knowledge accessible.
          </h1>

          <p>
            A dedicated workspace for enterprise knowledge
            retrieval, evidence, and connected organizational memory.
          </p>
        </div>

        <span className="auth-aside-footer">
          MEMORA · Enterprise knowledge
        </span>
      </aside>

      <section className="auth-main">
        <div className="auth-form-wrap">
          <Link className="back-link" to="/">
            ← Back to home
          </Link>

          <p className="eyebrow">COMPANY WORKSPACE</p>

          <h2>{title}</h2>

          <p className="auth-description">
            {description}
          </p>

          {children}

          <div className="auth-switch">
            {footer}
          </div>
        </div>
      </section>
    </main>
  );
}

// ============================================================
// SIGNUP PAGE
// ============================================================

function SignUp() {
  const navigate = useNavigate();

  const [form, setForm] = useState({
    name: "",
    company_name: "",
    email: "",
    password: "",
  });

  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  function update(event) {
    const { name, value } = event.target;

    setForm((previous) => ({
      ...previous,
      [name]: value,
    }));
  }

  async function submit(event) {
    event.preventDefault();

    setError("");
    setLoading(true);

    try {
      await apiRequest("/auth/register", {
        method: "POST",
        body: JSON.stringify(form),
      });

      // Registration succeeds, but does not automatically log in.
      navigate("/login", {
        replace: true,
        state: {
          registered: true,
          email: form.email.trim().toLowerCase(),
        },
      });
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthLayout
      title="Register your company"
      description="Create a company workspace and its administrator account."
      footer={
        <>
          Already registered? <Link to="/login">Log in</Link>
        </>
      }
    >
      <form className="auth-form" onSubmit={submit}>
        <label>
          Your full name
          <input
            name="name"
            value={form.name}
            onChange={update}
            placeholder="Enter your name"
            autoComplete="name"
            required
          />
        </label>

        <label>
          Company name
          <input
            name="company_name"
            value={form.company_name}
            onChange={update}
            placeholder="Enter your organization"
            autoComplete="organization"
            required
          />
        </label>

        <label>
          Work email
          <input
            type="email"
            name="email"
            value={form.email}
            onChange={update}
            placeholder="you@company.com"
            autoComplete="email"
            required
          />
        </label>

        <label>
          Password
          <input
            type="password"
            name="password"
            value={form.password}
            onChange={update}
            placeholder="At least 8 characters"
            autoComplete="new-password"
            minLength={8}
            maxLength={72}
            required
          />
        </label>

        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}

        <button
          type="submit"
          className="button button-primary auth-submit"
          disabled={loading}
        >
          {loading
            ? "Creating workspace..."
            : "Create company account"}
        </button>

        <p className="form-note">
          Registration creates a company workspace and sends an email
          verification link before your first login.
        </p>
      </form>
    </AuthLayout>
  );
}

// ============================================================
// LOGIN PAGE
// ============================================================

function Login({ onAuthenticated }) {
  const navigate = useNavigate();
  const location = useLocation();

  const [email, setEmail] = useState(
    location.state?.email || ""
  );

  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [needsVerification, setNeedsVerification] = useState(false);

  const [notice] = useState(() => {
    if (location.state?.notice) return location.state.notice;
    if (location.state?.registered) {
      return "Company registered successfully. Please verify your email address before logging in.";
    }
    return "";
  });

  const [loading, setLoading] = useState(false);

  async function submit(event) {
    event.preventDefault();

    setError("");
    setNeedsVerification(false);
    setLoading(true);

    try {
      const data = await apiRequest("/auth/login", {
        method: "POST",
        skipUnauthorizedHandler: true,
        body: JSON.stringify({
          email: email.trim().toLowerCase(),
          password,
        }),
      });

      // Update React authentication state immediately.
      onAuthenticated(data.user);

      // Navigate only after the login API returns success.
      navigate("/app", {
        replace: true,
      });
    } catch (err) {
      setError(err.message);
      if (err.status === 403 && /verify/i.test(err.message || "")) {
        setNeedsVerification(true);
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthLayout
      title="Welcome back"
      description="Log in to your organization's MEMORA workspace."
      footer={
        <>
          <div>
            New to MEMORA?{" "}
            <Link to="/signup">Register your company</Link>
          </div>
          <div style={{ marginTop: 8 }}>
            <Link to="/forgot-password">Forgot password?</Link>
            {" · "}
            <Link to="/verify-email">Verify or resend email</Link>
          </div>
        </>
      }
    >
      <form className="auth-form" onSubmit={submit}>
        {notice && (
          <p className="form-success" role="status">
            {notice}
          </p>
        )}

        <label>
          Work email
          <input
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@company.com"
            autoComplete="username"
            required
          />
        </label>

        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="Enter your password"
            autoComplete="current-password"
            required
          />
        </label>

        {error && (
          <p className="form-error" role="alert">
            {error}{" "}
            {needsVerification && (
              <Link
                to="/verify-email"
                state={{ email: email.trim().toLowerCase() }}
              >
                Resend verification email
              </Link>
            )}
          </p>
        )}

        <button
          type="submit"
          className="button button-primary auth-submit"
          disabled={loading}
        >
          {loading ? "Signing in..." : "Log in to MEMORA"}
        </button>
      </form>
    </AuthLayout>
  );
}

// ============================================================
// EMAIL VERIFICATION PAGE
// ============================================================

function VerifyEmail() {
  const location = useLocation();
  const [initialToken] = useState(() => extractTokenFromSearch(location.search));
  const [verifyStatus, setVerifyStatus] = useState(() =>
    initialToken ? "verifying" : "idle"
  );
  const [verifyMessage, setVerifyMessage] = useState("");
  const [verifyError, setVerifyError] = useState("");

  const [email, setEmail] = useState(location.state?.email || "");
  const [resendMessage, setResendMessage] = useState("");
  const [resendError, setResendError] = useState("");
  const [resending, setResending] = useState(false);
  const verificationAttempted = useRef(false);

  useEffect(() => {
    if (location.search) {
      window.history.replaceState({}, document.title, location.pathname);
    }
  }, [location.pathname, location.search]);

  useEffect(() => {
    if (!initialToken || verificationAttempted.current) return;
    verificationAttempted.current = true;

    apiRequest("/auth/verify-email", {
      method: "POST",
      skipUnauthorizedHandler: true,
      body: JSON.stringify({ token: initialToken }),
    })
      .then((data) => {
        setVerifyStatus("verified");
        setVerifyMessage(
          data.message || "Email verified successfully. You may now log in."
        );
      })
      .catch((err) => {
        setVerifyStatus("error");
        setVerifyError(err.message || "Verification link is invalid or has expired.");
      });
  }, [initialToken]);

  async function submitResend(event) {
    event.preventDefault();
    setResendMessage("");
    setResendError("");
    setResending(true);
    try {
      const data = await apiRequest("/auth/resend-verification", {
        method: "POST",
        skipUnauthorizedHandler: true,
        body: JSON.stringify({ email: email.trim().toLowerCase() }),
      });
      setResendMessage(data.message);
    } catch (err) {
      setResendError(err.message || "Unable to resend verification email.");
    } finally {
      setResending(false);
    }
  }

  return (
    <AuthLayout
      title="Verify your email"
      description="Confirm your email address or request a fresh verification link."
      footer={
        <>
          Already verified? <Link to="/login">Log in</Link>
        </>
      }
    >
      <div className="auth-form">
        {verifyStatus === "verifying" && (
          <p className="form-note" role="status">
            Verifying your email link...
          </p>
        )}
        {verifyMessage && (
          <p className="form-success" role="status">
            {verifyMessage} <Link to="/login">Proceed to login</Link>
          </p>
        )}
        {verifyError && (
          <p className="form-error" role="alert">
            {verifyError}
            {(verifyError.includes("already verified") || verifyError.includes("already been used")) && (
              <>
                {" "}
                <Link to="/login" style={{ fontWeight: 600, textDecoration: "underline" }}>
                  Log in to your account
                </Link>
              </>
            )}
          </p>
        )}

        <form className="auth-form" onSubmit={submitResend}>
          <label>
            Work email
            <input
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@company.com"
              autoComplete="email"
              required
            />
          </label>

          {resendMessage && (
            <p className="form-success" role="status">
              {resendMessage}
            </p>
          )}
          {resendError && (
            <p className="form-error" role="alert">
              {resendError}
            </p>
          )}

          <button
            type="submit"
            className="button button-primary auth-submit"
            disabled={resending}
          >
            {resending ? "Sending link..." : "Resend verification email"}
          </button>
        </form>
      </div>
    </AuthLayout>
  );
}

// ============================================================
// FORGOT PASSWORD PAGE
// ============================================================

function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setNotice("");
    setError("");
    setLoading(true);
    try {
      const data = await apiRequest("/auth/forgot-password", {
        method: "POST",
        skipUnauthorizedHandler: true,
        body: JSON.stringify({ email: email.trim().toLowerCase() }),
      });
      setNotice(data.message);
    } catch (err) {
      setError(err.message || "Unable to request password reset.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthLayout
      title="Reset your password"
      description="Enter your account email and we will send a single-use password reset link if an account matches."
      footer={
        <>
          Remembered your password? <Link to="/login">Back to login</Link>
        </>
      }
    >
      <form className="auth-form" onSubmit={submit}>
        {notice && (
          <p className="form-success" role="status">
            {notice}
          </p>
        )}

        <label>
          Work email
          <input
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@company.com"
            autoComplete="email"
            required
          />
        </label>

        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}

        <button
          type="submit"
          className="button button-primary auth-submit"
          disabled={loading}
        >
          {loading ? "Sending instructions..." : "Send password reset link"}
        </button>
      </form>
    </AuthLayout>
  );
}

// ============================================================
// RESET PASSWORD PAGE
// ============================================================

function ResetPassword() {
  const navigate = useNavigate();
  const location = useLocation();
  const [hasUrlToken] = useState(() => Boolean(extractTokenFromSearch(location.search)));
  const [token, setToken] = useState(() => extractTokenFromSearch(location.search));
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (location.search) {
      window.history.replaceState({}, document.title, location.pathname);
    }
  }, [location.pathname, location.search]);

  async function submit(event) {
    event.preventDefault();
    setError("");
    const validationErr = validateNewPasswordPair(password, confirmPassword);
    if (validationErr) {
      setError(validationErr);
      return;
    }
    if (!token.trim()) {
      setError("Reset token is required. Open the link from your reset email.");
      return;
    }
    setLoading(true);
    try {
      const data = await apiRequest("/auth/reset-password", {
        method: "POST",
        skipUnauthorizedHandler: true,
        body: JSON.stringify({
          token: token.trim(),
          password,
        }),
      });
      navigate("/login", {
        replace: true,
        state: {
          notice:
            data.message ||
            "Password reset successfully. Please log in with your new password.",
        },
      });
    } catch (err) {
      setError(err.message || "Unable to reset password.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthLayout
      title="Choose a new password"
      description="Set a new password for your MEMORA account. Existing sessions will be signed out."
      footer={
        <>
          Need a new link? <Link to="/forgot-password">Request password reset</Link>
        </>
      }
    >
      <form className="auth-form" onSubmit={submit}>
        {!hasUrlToken && (
          <label>
            Reset token
            <input
              type="password"
              value={token}
              onChange={(event) => setToken(event.target.value)}
              placeholder="Paste token from reset email"
              autoComplete="off"
              required
            />
          </label>
        )}

        <label>
          New password
          <input
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="At least 8 characters"
            autoComplete="new-password"
            minLength={8}
            maxLength={72}
            required
          />
        </label>

        <label>
          Confirm new password
          <input
            type="password"
            value={confirmPassword}
            onChange={(event) => setConfirmPassword(event.target.value)}
            placeholder="Re-enter your new password"
            autoComplete="new-password"
            minLength={8}
            maxLength={72}
            required
          />
        </label>

        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}

        <button
          type="submit"
          className="button button-primary auth-submit"
          disabled={loading}
        >
          {loading ? "Updating password..." : "Reset password"}
        </button>
      </form>
    </AuthLayout>
  );
}

// ============================================================
// ACCEPT INVITATION PAGE
// ============================================================

function AcceptInvite() {
  const navigate = useNavigate();
  const location = useLocation();
  const [hasUrlToken] = useState(() => Boolean(extractTokenFromSearch(location.search)));
  const [token, setToken] = useState(() => extractTokenFromSearch(location.search));
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (location.search) {
      window.history.replaceState({}, document.title, location.pathname);
    }
  }, [location.pathname, location.search]);

  async function submit(event) {
    event.preventDefault();
    setError("");
    if (!name.trim()) {
      setError("Please enter your full name.");
      return;
    }
    const validationErr = validateNewPasswordPair(password, confirmPassword);
    if (validationErr) {
      setError(validationErr);
      return;
    }
    if (!token.trim()) {
      setError("Invitation token is required. Open the link from your invitation email.");
      return;
    }
    setLoading(true);
    try {
      const data = await apiRequest("/auth/invitations/accept", {
        method: "POST",
        skipUnauthorizedHandler: true,
        body: JSON.stringify({
          token: token.trim(),
          name: name.trim(),
          password,
        }),
      });
      navigate("/login", {
        replace: true,
        state: {
          email: data.user?.email || "",
          notice: "Invitation accepted. You can now log in to your company workspace.",
        },
      });
    } catch (err) {
      setError(err.message || "Unable to accept invitation.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthLayout
      title="Accept workspace invitation"
      description="Complete your profile and choose a password to join your organization's MEMORA workspace."
      footer={
        <>
          Already have an account? <Link to="/login">Log in</Link>
        </>
      }
    >
      <form className="auth-form" onSubmit={submit}>
        {!hasUrlToken && (
          <label>
            Invitation token
            <input
              type="password"
              value={token}
              onChange={(event) => setToken(event.target.value)}
              placeholder="Paste token from invitation email"
              autoComplete="off"
              required
            />
          </label>
        )}

        <label>
          Your full name
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="Enter your name"
            autoComplete="name"
            maxLength={120}
            required
          />
        </label>

        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="At least 8 characters"
            autoComplete="new-password"
            minLength={8}
            maxLength={72}
            required
          />
        </label>

        <label>
          Confirm password
          <input
            type="password"
            value={confirmPassword}
            onChange={(event) => setConfirmPassword(event.target.value)}
            placeholder="Re-enter your password"
            autoComplete="new-password"
            minLength={8}
            maxLength={72}
            required
          />
        </label>

        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}

        <button
          type="submit"
          className="button button-primary auth-submit"
          disabled={loading}
        >
          {loading ? "Joining workspace..." : "Accept invitation"}
        </button>
      </form>
    </AuthLayout>
  );
}

// ============================================================
// PROTECTED ROUTE
// ============================================================

function ProtectedRoute({
  user,
  checking,
  children,
}) {
  const location = useLocation();

  if (checking) {
    return (
      <div className="page-loading">
        Loading your workspace...
      </div>
    );
  }

  if (!user) {
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: location.pathname }}
      />
    );
  }

  return children;
}


function MemoraGraphNode({ data }) {
  const isReview = data.validationStatus === "REVIEW";
  const isTarget = data.nodeKind === "relationship_target";
  const cat = String(data.category || "").toUpperCase();
  const catClass =
    cat === "ROLE"
      ? "kg-cat-role"
      : cat === "DEPARTMENT"
        ? "kg-cat-department"
        : cat === "TECHNOLOGY"
          ? "kg-cat-technology"
          : cat === "ACTOR"
            ? "kg-cat-actor"
            : cat === "ORGANIZATION"
              ? "kg-cat-organization"
              : "kg-cat-default";
  const isCompany = data.provenance === "company_uploaded";

  const visualClass =
    data.visualState === "selected"
      ? "kg-state-selected"
      : data.visualState === "neighbor"
        ? "kg-state-neighbor"
        : data.visualState === "dimmed"
          ? "kg-state-dimmed"
          : "";

  const width = isTarget
    ? GRAPH_LAYOUT_METRICS.targetWidth
    : GRAPH_LAYOUT_METRICS.curatedWidth;

  return (
    <div
      className={`kg-node-card ${catClass} ${isTarget ? "kg-node-target" : ""} ${isReview ? "kg-node-review" : ""} ${visualClass}`}
      style={{ width }}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="kg-handle"
        isConnectable={false}
      />

      <div className="kg-node-header">
        {data.entityId ? (
          <span className="kg-id-chip">{data.entityId}</span>
        ) : null}
        <span className={`kg-type-chip ${catClass} ${isTarget ? "kg-type-target" : ""}`}>
          {isTarget ? "CONCEPT TARGET" : data.category}
        </span>
        <span className={`kg-prov-chip ${isCompany ? "company" : "shared"}`}>
          {isCompany ? "Company" : "Shared"}
        </span>
        <span className={`kg-node-status ${isReview ? "review" : "accept"}`}>
          {data.validationStatus}
        </span>
      </div>

      <div className="kg-node-title" title={data.label}>
        {data.label}
      </div>

      <div className="kg-node-links">
        {data.linkCount > 0
          ? `${data.linkCount} ${data.linkCount === 1 ? "relationship" : "relationships"}`
          : "Standalone curated entity"}
      </div>

      <Handle
        type="source"
        position={Position.Right}
        className="kg-handle"
        isConnectable={false}
      />
    </div>
  );
}

const GRAPH_NODE_TYPES = { memoraNode: MemoraGraphNode };

function KnowledgeGraphCanvas({
  nodes,
  edges,
  filterKey,
  fitActionRef,
  onSelectNode,
  onSelectEdge,
  onClearSelection,
}) {
  const { fitView } = useReactFlow();
  const containerRef = useRef(null);

  useEffect(() => {
    fitActionRef.current = () => {
      fitView({ padding: 0.14, duration: 240 });
    };
    return () => {
      fitActionRef.current = null;
    };
  }, [fitActionRef, fitView]);

  useEffect(() => {
    if (nodes.length === 0) return undefined;
    let rafId = 0;
    const timer = setTimeout(() => {
      rafId = window.requestAnimationFrame(() => {
        fitView({ padding: 0.14, duration: 240 });
      });
    }, 30);
    return () => {
      clearTimeout(timer);
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [fitView, filterKey, nodes.length]);

  useEffect(() => {
    const element = containerRef.current;
    if (!element || typeof ResizeObserver === "undefined") return undefined;

    let debounceTimer = null;
    const observer = new ResizeObserver(() => {
      if (debounceTimer) clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => {
        fitView({ padding: 0.14, duration: 180 });
      }, 140);
    });
    observer.observe(element);

    return () => {
      observer.disconnect();
      if (debounceTimer) clearTimeout(debounceTimer);
    };
  }, [fitView]);

  return (
    <div className="graph-canvas" ref={containerRef}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={GRAPH_NODE_TYPES}
        fitView
        fitViewOptions={{ padding: 0.14 }}
        minZoom={0.18}
        maxZoom={2.0}
        nodesDraggable
        nodesConnectable={false}
        elementsSelectable
        panOnDrag
        zoomOnScroll
        onNodeClick={(_, node) => onSelectNode(node.id)}
        onEdgeClick={(_, edge) => onSelectEdge(edge.id)}
        onPaneClick={onClearSelection}
        proOptions={{ hideAttribution: true }}
      >
        <Background color="#e9e4e6" gap={24} />
        <Controls showInteractive={false} />
        <MiniMap
          pannable
          zoomable
          nodeColor={(node) =>
            node?.data?.validationStatus === "REVIEW"
              ? "#d97706"
              : node?.data?.nodeKind === "relationship_target"
                ? "#9c7180"
                : "#6d1f35"
          }
          maskColor="rgba(246,244,242,0.72)"
        />
      </ReactFlow>
    </div>
  );
}

function KnowledgeGraph() {
  const [viewMode, setViewMode] = useState("explorer");
  const [entities, setEntities] = useState([]);
  const [relationships, setRelationships] = useState([]);
  const [overviewData, setOverviewData] = useState(null);
  const [graphHealth, setGraphHealth] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [includeReview, setIncludeReview] = useState(false);
  const [statusFilter, setStatusFilter] = useState("All");
  const [relTypeFilter, setRelTypeFilter] = useState("All");
  const [provenanceFilter, setProvenanceFilter] = useState("All");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("All");
  const [selectedNodeId, setSelectedNodeId] = useState(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState(null);
  const [entityDetail, setEntityDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [neighborLoading, setNeighborLoading] = useState(false);
  const [neighborFeedback, setNeighborFeedback] = useState("");
  const [reloadToken, setReloadToken] = useState(0);
  const fitActionRef = useRef(null);

  useEffect(() => {
    let active = true;
    const reviewFlag = includeReview ? "true" : "false";

    Promise.all([
      apiRequest(`/company/graph/entities?include_review=${reviewFlag}&limit=200`).catch(() =>
        apiRequest(`/graph/entities?include_review=${reviewFlag}&limit=200`),
      ),
      apiRequest(`/company/graph/relationships?include_review=${reviewFlag}&top_k=200`).catch(() =>
        apiRequest(`/graph/relationships?include_review=${reviewFlag}&top_k=200`),
      ),
      apiRequest("/company/graph/overview").catch(() =>
        apiRequest("/graph/overview").catch(() => null),
      ),
      apiRequest("/graph/health").catch(() => null),
    ])
      .then(([entityRes, relRes, overviewRes, healthRes]) => {
        if (!active) return;
        setEntities(Array.isArray(entityRes?.entities) ? entityRes.entities : []);
        setRelationships(
          Array.isArray(relRes?.relationships) ? relRes.relationships : [],
        );
        setOverviewData(overviewRes || null);
        setGraphHealth(healthRes || null);
        setError("");
      })
      .catch((err) => {
        if (!active) return;
        setError(err.message || "Unable to load the Knowledge Graph.");
        setEntities([]);
        setRelationships([]);
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [includeReview, reloadToken]);

  function triggerReload(nextIncludeReview = includeReview) {
    setLoading(true);
    setError("");
    setSelectedNodeId(null);
    setSelectedEdgeId(null);
    setEntityDetail(null);
    setNeighborFeedback("");
    if (nextIncludeReview !== includeReview) {
      setIncludeReview(nextIncludeReview);
      if (!nextIncludeReview) {
        setStatusFilter("All");
      }
    } else {
      setReloadToken((value) => value + 1);
    }
  }

  const graphData = useMemo(
    () =>
      buildLiveGraphData({
        entities,
        relationships,
        search,
        typeFilter: category,
        relTypeFilter,
        statusFilter,
        provenanceFilter,
      }),
    [entities, relationships, search, category, relTypeFilter, statusFilter, provenanceFilter],
  );

  const visibleNodeIdSet = useMemo(
    () => new Set(graphData.nodes.map((node) => node.id)),
    [graphData.nodes],
  );
  const visibleEdgeIdSet = useMemo(
    () => new Set(graphData.edges.map((edge) => edge.id)),
    [graphData.edges],
  );

  const activeNodeId =
    selectedNodeId && visibleNodeIdSet.has(selectedNodeId) ? selectedNodeId : null;
  const activeEdgeId =
    selectedEdgeId && visibleEdgeIdSet.has(selectedEdgeId) ? selectedEdgeId : null;

  const selectedNode = graphData.nodes.find((node) => node.id === activeNodeId) || null;
  const selectedEdge = graphData.edges.find((edge) => edge.id === activeEdgeId) || null;

  const handleSelectNode = (nodeId) => {
    setSelectedEdgeId(null);
    setSelectedNodeId(nodeId);
    setEntityDetail(null);
    setNeighborFeedback("");

    const targetNode = graphData.allNodes.find((n) => n.id === nodeId);
    const lookupKey = targetNode?.data?.entityId || targetNode?.data?.label || nodeId;
    if (lookupKey) {
      setDetailLoading(true);
      apiRequest(`/company/graph/entities/${encodeURIComponent(lookupKey)}`)
        .catch(() => apiRequest(`/graph/entities/${encodeURIComponent(lookupKey)}`))
        .then((data) => {
          setEntityDetail(data);
        })
        .catch(() => {
          setEntityDetail(null);
        })
        .finally(() => {
          setDetailLoading(false);
        });
    }
  };

  const focusEntity = (targetIdOrName) => {
    if (!targetIdOrName) return;
    setViewMode("explorer");
    const targetStr = String(targetIdOrName).toLowerCase();
    const found = graphData.allNodes.find(
      (n) =>
        n.id.toLowerCase() === targetStr ||
        (n.data?.entityId && String(n.data.entityId).toLowerCase() === targetStr) ||
        (n.data?.label && String(n.data.label).toLowerCase() === targetStr),
    );
    if (found) {
      handleSelectNode(found.id);
    } else {
      handleSelectNode(targetIdOrName);
    }
  };

  const handleExpandNeighbors = (depth = 1) => {
    if (!selectedNode) return;
    const lookupKey = selectedNode.data.entityId || selectedNode.data.label || selectedNode.id;
    setNeighborLoading(true);
    setNeighborFeedback("");
    const reviewFlag = includeReview ? "true" : "false";

    apiRequest(
      `/company/graph/entities/${encodeURIComponent(lookupKey)}/neighbors?depth=${depth}&limit=50&include_review=${reviewFlag}`,
    )
      .catch(() =>
        apiRequest(
          `/graph/entities/${encodeURIComponent(lookupKey)}/neighbors?depth=${depth}&limit=50&include_review=${reviewFlag}`,
        ),
      )
      .then((data) => {
        if (!data || !Array.isArray(data.entities) || data.entities.length === 0) {
          setNeighborFeedback("No additional neighbors found for this entity.");
          return;
        }

        setEntities((prev) => {
          const existingIds = new Set(prev.map((e) => e.entity_id || e.canonical_name));
          const toAdd = data.entities.filter(
            (e) => !existingIds.has(e.entity_id || e.canonical_name),
          );
          return toAdd.length > 0 ? [...prev, ...toAdd] : prev;
        });

        if (Array.isArray(data.relationships) && data.relationships.length > 0) {
          setRelationships((prev) => {
            const existingRelIds = new Set(
              prev.map(
                (r) =>
                  r.relationship_id ||
                  `${r.source}-${r.relationship}-${r.target}`,
              ),
            );
            const toAdd = data.relationships.filter(
              (r) =>
                !existingRelIds.has(
                  r.relationship_id ||
                    `${r.source}-${r.relationship}-${r.target}`,
                ),
            );
            return toAdd.length > 0 ? [...prev, ...toAdd] : prev;
          });
        }

        setNeighborFeedback(
          `Expanded: +${data.entity_count} entities and +${data.relationship_count} relationships (${depth}-hop).`,
        );
      })
      .catch((err) => {
        setNeighborFeedback(err.message || "Failed to expand neighbors.");
      })
      .finally(() => {
        setNeighborLoading(false);
      });
  };

  const { highlightedNodeIds, highlightedEdgeIds, hasSelection } = useMemo(() => {
    const nodeIds = new Set();
    const edgeIds = new Set();

    if (activeNodeId) {
      nodeIds.add(activeNodeId);
      for (const edge of graphData.edges) {
        if (edge.source === activeNodeId || edge.target === activeNodeId) {
          edgeIds.add(edge.id);
          nodeIds.add(edge.source);
          nodeIds.add(edge.target);
        }
      }
    } else if (activeEdgeId) {
      const edge = graphData.edges.find((item) => item.id === activeEdgeId);
      if (edge) {
        edgeIds.add(edge.id);
        nodeIds.add(edge.source);
        nodeIds.add(edge.target);
      }
    }

    return {
      highlightedNodeIds: nodeIds,
      highlightedEdgeIds: edgeIds,
      hasSelection: Boolean(activeNodeId || activeEdgeId),
    };
  }, [activeNodeId, activeEdgeId, graphData.edges]);

  const styledNodes = useMemo(
    () =>
      graphData.nodes.map((node) => {
        const isPrimarySelected = node.id === activeNodeId;
        const isHighlighted = highlightedNodeIds.has(node.id);
        const visualState = !hasSelection
          ? "default"
          : isPrimarySelected || (activeEdgeId && isHighlighted)
            ? "selected"
            : isHighlighted
              ? "neighbor"
              : "dimmed";

        return {
          ...node,
          selected: isPrimarySelected,
          data: {
            ...node.data,
            visualState,
          },
          style: {
            background: "transparent",
            border: "none",
            padding: 0,
            boxShadow: "none",
          },
        };
      }),
    [graphData.nodes, activeNodeId, activeEdgeId, highlightedNodeIds, hasSelection],
  );

  const styledEdges = useMemo(
    () =>
      graphData.edges.map((edge) => {
        const isReviewEdge = edge.data.validationStatus === "REVIEW";
        const isHighlighted = highlightedEdgeIds.has(edge.id);
        const baseStroke = isReviewEdge ? "#d97706" : "#8f5f70";

        return {
          ...edge,
          type: "smoothstep",
          pathOptions: { borderRadius: 14 },
          animated: hasSelection && isHighlighted,
          zIndex: isHighlighted ? 20 : 1,
          markerEnd: {
            type: MarkerType.ArrowClosed,
            width: 16,
            height: 16,
            color: isHighlighted ? "#6d1f35" : baseStroke,
          },
          style: {
            stroke: isHighlighted ? "#6d1f35" : baseStroke,
            strokeWidth: isHighlighted ? 2.4 : 1.5,
            strokeDasharray: isReviewEdge ? "5 4" : undefined,
            opacity: hasSelection && !isHighlighted ? 0.16 : 0.9,
          },
          labelStyle: {
            fill: isHighlighted
              ? "#6d1f35"
              : isReviewEdge
                ? "#92400e"
                : "#4a3e44",
            fontSize: 10,
            fontWeight: 700,
            opacity: hasSelection && !isHighlighted ? 0.25 : 1,
          },
          labelBgStyle: {
            fill: isReviewEdge ? "#fffbeb" : "#ffffff",
            fillOpacity: hasSelection && !isHighlighted ? 0.3 : 0.94,
          },
          labelBgPadding: [6, 3],
          labelBgBorderRadius: 6,
        };
      }),
    [graphData.edges, highlightedEdgeIds, hasSelection],
  );

  const categories = ["All", ...graphData.entityTypes];
  const relTypes = ["All", ...(graphData.relationshipTypes || [])];
  const quarantinedTotal =
    graphHealth?.quarantined_count ??
    ((graphHealth?.curated_counts?.quarantined_entities || 0) +
      (graphHealth?.curated_counts?.quarantined_relationships || 0));
  const filterKey = `${includeReview}-${category}-${relTypeFilter}-${statusFilter}-${provenanceFilter}-${search}-${reloadToken}`;

  return (
    <section className="graph-page">
      <div className="page-heading">
        <p className="eyebrow">CONNECTED ORGANIZATIONAL KNOWLEDGE</p>
        <h1>Knowledge Graph</h1>
        <p className="page-description">
          Explore curated organizational entities, source-backed relationships, and interactive multi-hop knowledge.
        </p>
      </div>

      <div className="graph-view-tabs">
        <button
          type="button"
          className={`graph-tab-btn ${viewMode === "explorer" ? "active" : ""}`}
          onClick={() => setViewMode("explorer")}
        >
          Interactive Explorer
        </button>
        <button
          type="button"
          className={`graph-tab-btn ${viewMode === "analytics" ? "active" : ""}`}
          onClick={() => setViewMode("analytics")}
        >
          Graph Analytics & Hubs
        </button>
      </div>

      <div className="graph-notice">
        <strong>
          {graphHealth?.active_backend === "neo4j"
            ? "Live Neo4j Graph"
            : "Live Curated Graph"}
        </strong>
        <span>
          Showing live records from the MEMORA Knowledge Graph. Only{" "}
          <code>ACCEPT</code> records are used in active reasoning
          {quarantinedTotal > 0
            ? `; ${quarantinedTotal} unverified items are held in REVIEW quarantine`
            : ""}
          .
        </span>

        <label className="graph-review-toggle">
          <input
            type="checkbox"
            checked={includeReview}
            onChange={(event) => triggerReload(event.target.checked)}
          />
          Include REVIEW records
        </label>
      </div>

      {loading && (
        <div className="feedback-panel">
          <h3>Loading Knowledge Graph</h3>
          <p>Retrieving curated entities, relationships, and analytics from MEMORA.</p>
          <div className="loading-bar" />
        </div>
      )}

      {error && !loading && (
        <div className="feedback-panel error-panel">
          <h3>Unable to load Knowledge Graph</h3>
          <p>{error}</p>
          <button
            type="button"
            className="decision-retry"
            onClick={() => triggerReload(includeReview)}
          >
            Try again
          </button>
        </div>
      )}

      {!loading && !error && viewMode === "explorer" && (
        <>
          <div className="graph-toolbar">
            <input
              aria-label="Search graph entities"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search entities, concept targets, IDs or evidence..."
            />

            <select
              aria-label="Filter entities by type"
              value={category}
              onChange={(event) => setCategory(event.target.value)}
            >
              {categories.map((item) => (
                <option key={item} value={item}>
                  {item === "All" ? "All entity types" : item}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter entities by relationship type"
              value={relTypeFilter}
              onChange={(event) => setRelTypeFilter(event.target.value)}
            >
              {relTypes.map((item) => (
                <option key={item} value={item}>
                  {item === "All" ? "All relationship types" : item}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter graph by validation status"
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value)}
            >
              <option value="All">All statuses</option>
              <option value="ACCEPT">ACCEPT (Verified)</option>
              {includeReview && <option value="REVIEW">REVIEW (Quarantined)</option>}
            </select>

            <select
              aria-label="Filter graph by provenance"
              value={provenanceFilter}
              onChange={(event) => setProvenanceFilter(event.target.value)}
            >
              <option value="All">All provenance</option>
              <option value="shared">Shared Baseline</option>
              <option value="company">Company Uploads</option>
            </select>

            <button
              type="button"
              className="graph-reset graph-fit-btn"
              onClick={() => fitActionRef.current?.()}
            >
              Fit to screen
            </button>

            <button
              type="button"
              className="graph-reset"
              onClick={() => {
                setSearch("");
                setCategory("All");
                setRelTypeFilter("All");
                setStatusFilter("All");
                setProvenanceFilter("All");
                setSelectedNodeId(null);
                setSelectedEdgeId(null);
                setEntityDetail(null);
                setNeighborFeedback("");
              }}
            >
              Reset
            </button>

            <button
              type="button"
              className="graph-reset"
              onClick={() => triggerReload(includeReview)}
            >
              ↻ Refresh
            </button>
          </div>

          <div className="graph-stats">
            <div>
              <strong>{graphData.counts.visibleCuratedEntities}</strong>
              <span>
                Curated entities ({graphData.counts.curatedEntitiesAll} in KG)
              </span>
            </div>
            <div>
              <strong>{graphData.counts.visibleConceptTargets}</strong>
              <span>Linked concept targets</span>
            </div>
            <div>
              <strong>{graphData.edges.length}</strong>
              <span>
                Visible relationships ({graphData.counts.acceptEdges} ACCEPT)
              </span>
            </div>
            {includeReview && (
              <div>
                <strong>
                  {graphData.counts.reviewCuratedEntities + graphData.counts.reviewEdges}
                </strong>
                <span>REVIEW items shown</span>
              </div>
            )}
          </div>

          <div className="graph-legend">
            <span className="graph-legend-item">
              <span className="graph-legend-swatch curated" />
              Curated Entity (ACCEPT)
            </span>
            <span className="graph-legend-item">
              <span className="graph-legend-swatch target" />
              Linked Concept Target
            </span>
            {includeReview && (
              <span className="graph-legend-item">
                <span className="graph-legend-swatch review" />
                Quarantined REVIEW
              </span>
            )}
            <span className="graph-legend-hint">
              Drag canvas to pan · Scroll to zoom · Click any node to inspect details & expand neighbors
            </span>
          </div>

          <div className="graph-workspace">
            {graphData.allNodes.length === 0 ? (
              <div className="graph-canvas">
                <div className="graph-empty">
                  <h3>No Knowledge Graph records returned</h3>
                  <p>
                    The backend returned zero graph entities and relationships for the current view.
                  </p>
                </div>
              </div>
            ) : graphData.nodes.length > 0 ? (
              <ReactFlowProvider>
                <KnowledgeGraphCanvas
                  nodes={styledNodes}
                  edges={styledEdges}
                  filterKey={filterKey}
                  fitActionRef={fitActionRef}
                  onSelectNode={handleSelectNode}
                  onSelectEdge={(edgeId) => {
                    setSelectedNodeId(null);
                    setSelectedEdgeId(edgeId);
                    setEntityDetail(null);
                    setNeighborFeedback("");
                  }}
                  onClearSelection={() => {
                    setSelectedNodeId(null);
                    setSelectedEdgeId(null);
                    setEntityDetail(null);
                    setNeighborFeedback("");
                  }}
                />
              </ReactFlowProvider>
            ) : (
              <div className="graph-canvas">
                <div className="graph-empty">
                  <h3>No matching entities</h3>
                  <p>Try another search term, entity type, relationship, or validation status filter.</p>
                </div>
              </div>
            )}

            <aside className="graph-details">
              <span className="placeholder-label">
                {selectedEdge ? "RELATIONSHIP DETAILS" : "ENTITY DETAILS"}
              </span>

              {selectedEdge ? (
                <>
                  <h2>
                    {selectedEdge.data.sourceLabel} → {selectedEdge.data.targetLabel}
                  </h2>
                  <div className="graph-badge-row">
                    <span className="graph-type">{selectedEdge.data.relationship}</span>
                    <span
                      className={`graph-status-badge ${
                        selectedEdge.data.validationStatus === "REVIEW"
                          ? "graph-status-review"
                          : "graph-status-accept"
                      }`}
                    >
                      {selectedEdge.data.validationStatus}
                    </span>
                    <span
                      className={`graph-prov-badge ${
                        selectedEdge.data.provenance === "company_uploaded"
                          ? "company"
                          : "shared"
                      }`}
                    >
                      {selectedEdge.data.provenance === "company_uploaded"
                        ? "Company Upload"
                        : "Shared Baseline"}
                    </span>
                  </div>

                  <div className="graph-details-actions">
                    <button
                      type="button"
                      className="graph-chip-action"
                      onClick={() => focusEntity(selectedEdge.source)}
                    >
                      Inspect source
                    </button>
                    <button
                      type="button"
                      className="graph-chip-action"
                      onClick={() => focusEntity(selectedEdge.target)}
                    >
                      Inspect target
                    </button>
                    <button
                      type="button"
                      className="graph-chip-action"
                      onClick={() => {
                        setSelectedEdgeId(null);
                        setSelectedNodeId(null);
                      }}
                    >
                      Clear focus
                    </button>
                  </div>

                  <div className="graph-provenance-meta">
                    {selectedEdge.data.relationshipId && (
                      <span>
                        <strong>Relationship ID:</strong>{" "}
                        {selectedEdge.data.relationshipId}
                      </span>
                    )}
                    {selectedEdge.data.sourceDocument && (
                      <span>
                        <strong>Document:</strong> {selectedEdge.data.sourceDocument}
                      </span>
                    )}
                    {selectedEdge.data.sourceDocId && (
                      <span>
                        <strong>Doc ID:</strong> {selectedEdge.data.sourceDocId}
                      </span>
                    )}
                    {selectedEdge.data.sourceChunkId && (
                      <span>
                        <strong>Chunk ID:</strong> {selectedEdge.data.sourceChunkId}
                      </span>
                    )}
                    {selectedEdge.data.confidence && (
                      <span>
                        <strong>Confidence:</strong> {selectedEdge.data.confidence}
                      </span>
                    )}
                    {selectedEdge.data.validationReason && (
                      <span>
                        <strong>Validation note:</strong>{" "}
                        {selectedEdge.data.validationReason}
                      </span>
                    )}
                  </div>

                  {selectedEdge.data.evidence && (
                    <>
                      <h3>Supporting evidence</h3>
                      <p className="graph-evidence-quote">{selectedEdge.data.evidence}</p>
                    </>
                  )}
                </>
              ) : selectedNode ? (
                <>
                  <h2>{selectedNode.data.label}</h2>
                  <div className="graph-badge-row">
                    <span className="graph-type">{selectedNode.data.category}</span>
                    <span
                      className={`graph-status-badge ${
                        selectedNode.data.validationStatus === "REVIEW"
                          ? "graph-status-review"
                          : "graph-status-accept"
                      }`}
                    >
                      {selectedNode.data.validationStatus}
                    </span>
                    <span
                      className={`graph-prov-badge ${
                        selectedNode.data.provenance === "company_uploaded"
                          ? "company"
                          : "shared"
                      }`}
                    >
                      {selectedNode.data.provenance === "company_uploaded"
                        ? "Company Upload"
                        : "Shared Baseline"}
                    </span>
                  </div>

                  <div className="graph-details-actions">
                    <button
                      type="button"
                      className="graph-chip-action"
                      onClick={() => {
                        setSelectedNodeId(null);
                        setSelectedEdgeId(null);
                        setEntityDetail(null);
                        setNeighborFeedback("");
                      }}
                    >
                      Clear focus
                    </button>
                    <button
                      type="button"
                      className="graph-expand-btn"
                      disabled={neighborLoading}
                      onClick={() => handleExpandNeighbors(1)}
                      title="Expand 1-hop direct neighbors"
                    >
                      {neighborLoading ? "Expanding..." : "+ Expand 1-Hop"}
                    </button>
                    <button
                      type="button"
                      className="graph-expand-btn"
                      disabled={neighborLoading}
                      onClick={() => handleExpandNeighbors(2)}
                      title="Expand 2-hop graph neighborhood"
                    >
                      {neighborLoading ? "Expanding..." : "+ Expand 2-Hops"}
                    </button>
                  </div>

                  {neighborFeedback && (
                    <div className="graph-neighbor-msg">{neighborFeedback}</div>
                  )}

                  <div className="graph-provenance-meta">
                    {selectedNode.data.entityId && (
                      <span>
                        <strong>Entity ID:</strong> {selectedNode.data.entityId}
                      </span>
                    )}
                    <span>
                      <strong>Degree:</strong>{" "}
                      {entityDetail?.degree
                        ? `${entityDetail.degree.total} (In: ${entityDetail.degree.in_degree}, Out: ${entityDetail.degree.out_degree})`
                        : `${selectedNode.data.linkCount} connections`}
                    </span>
                    <span>
                      <strong>Kind:</strong>{" "}
                      {selectedNode.data.nodeKind === "curated_entity"
                        ? "Curated KG Entity"
                        : "Linked Concept Target"}
                    </span>
                    {selectedNode.data.sourceDocument && (
                      <span>
                        <strong>Source document:</strong>{" "}
                        {selectedNode.data.sourceDocument}
                      </span>
                    )}
                    {selectedNode.data.sourceDocId && (
                      <span>
                        <strong>Doc ID:</strong> {selectedNode.data.sourceDocId}
                      </span>
                    )}
                    {selectedNode.data.validationReason && (
                      <span>
                        <strong>Validation note:</strong>{" "}
                        {selectedNode.data.validationReason}
                      </span>
                    )}
                  </div>

                  {detailLoading && (
                    <p className="graph-detail-loading">Loading entity details & connections...</p>
                  )}

                  {entityDetail?.connected_entities?.length > 0 && (
                    <div className="graph-connected-chips-section">
                      <h3>Connected Entities ({entityDetail.connected_entities.length})</h3>
                      <div className="graph-connected-chips">
                        {entityDetail.connected_entities.map((conn) => (
                          <button
                            key={conn.entity_id || conn.canonical_name}
                            type="button"
                            className="graph-entity-chip-btn"
                            onClick={() => focusEntity(conn.entity_id || conn.canonical_name)}
                            title={`Focus ${conn.canonical_name} (${conn.connection_count} links)`}
                          >
                            <span className="chip-name">{conn.canonical_name}</span>
                            <span className="chip-cat">{conn.category}</span>
                            <span className="chip-cnt">{conn.connection_count}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {entityDetail?.incoming_edges?.length > 0 && (
                    <div className="graph-edges-section">
                      <h3>Incoming Relationships ({entityDetail.incoming_edges.length})</h3>
                      {entityDetail.incoming_edges.map((edge) => (
                        <div key={edge.relationship_id} className="graph-connection">
                          <strong>
                            {edge.source} → <em>{edge.relationship}</em> → {selectedNode.data.label}
                          </strong>
                          {edge.source_doc_id && (
                            <span>
                              Doc: {edge.source_doc_id}
                              {edge.source_chunk_id ? ` · Chunk: ${edge.source_chunk_id}` : ""}
                            </span>
                          )}
                          {edge.evidence && (
                            <span className="graph-evidence-quote">{edge.evidence}</span>
                          )}
                        </div>
                      ))}
                    </div>
                  )}

                  {entityDetail?.outgoing_edges?.length > 0 && (
                    <div className="graph-edges-section">
                      <h3>Outgoing Relationships ({entityDetail.outgoing_edges.length})</h3>
                      {entityDetail.outgoing_edges.map((edge) => (
                        <div key={edge.relationship_id} className="graph-connection">
                          <strong>
                            {selectedNode.data.label} → <em>{edge.relationship}</em> → {edge.target}
                          </strong>
                          {edge.source_doc_id && (
                            <span>
                              Doc: {edge.source_doc_id}
                              {edge.source_chunk_id ? ` · Chunk: ${edge.source_chunk_id}` : ""}
                            </span>
                          )}
                          {edge.evidence && (
                            <span className="graph-evidence-quote">{edge.evidence}</span>
                          )}
                        </div>
                      ))}
                    </div>
                  )}

                  {!entityDetail && (
                    <>
                      <h3>Connected relationships</h3>
                      {graphData.edges.filter(
                        (edge) =>
                          edge.source === selectedNode.id || edge.target === selectedNode.id,
                      ).length === 0 ? (
                        <p>No relationships linked to this entity in the active view.</p>
                      ) : (
                        graphData.edges
                          .filter(
                            (edge) =>
                              edge.source === selectedNode.id ||
                              edge.target === selectedNode.id,
                          )
                          .map((edge) => {
                            const otherLabel =
                              edge.source === selectedNode.id
                                ? edge.data.targetLabel
                                : edge.data.sourceLabel;
                            return (
                              <button
                                type="button"
                                className="graph-connection graph-connection-button"
                                key={edge.id}
                                onClick={() => {
                                  setSelectedNodeId(null);
                                  setSelectedEdgeId(edge.id);
                                }}
                              >
                                <strong>
                                  {edge.data.relationship} → {otherLabel} (
                                  {edge.data.validationStatus})
                                </strong>
                                {edge.data.sourceDocId && (
                                  <span>
                                    Doc: {edge.data.sourceDocId}
                                    {edge.data.sourceChunkId
                                      ? ` · Chunk: ${edge.data.sourceChunkId}`
                                      : ""}
                                  </span>
                                )}
                                {edge.data.evidence && (
                                  <span className="graph-evidence-quote">
                                    {edge.data.evidence}
                                  </span>
                                )}
                              </button>
                            );
                          })
                      )}
                    </>
                  )}
                </>
              ) : (
                <>
                  <h2>Select an entity or edge</h2>
                  <p>
                    Click any node or relationship in the graph to highlight its neighborhood, expand multi-hop connections, and inspect its{" "}
                    <code>ACCEPT</code>/<code>REVIEW</code> status, supporting evidence,
                    and document provenance.
                  </p>
                </>
              )}
            </aside>
          </div>

          <p className="graph-footnote">
            Live data loaded from MEMORA Knowledge Graph endpoints ({graphData.counts.curatedEntitiesAll} curated entities,{" "}
            {graphData.counts.conceptTargetsAll} linked concept targets,{" "}
            {graphData.counts.totalRelationships} relationships). Quarantined REVIEW entries are excluded from active RAG reasoning.
          </p>
        </>
      )}

      {!loading && !error && viewMode === "analytics" && (
        <div className="graph-analytics-container">
          <div className="graph-analytics-kpis">
            <div className="graph-analytics-kpi-card">
              <span className="kpi-title">Total Entities</span>
              <span className="kpi-val">
                {overviewData?.total_entities ?? graphData.counts.totalEntities}
              </span>
              <span className="kpi-sub">
                Shared: {overviewData?.shared_entities ?? "—"} · Company:{" "}
                {overviewData?.company_entities ?? "0"}
              </span>
            </div>

            <div className="graph-analytics-kpi-card">
              <span className="kpi-title">Total Relationships</span>
              <span className="kpi-val">
                {overviewData?.total_relationships ?? graphData.counts.totalRelationships}
              </span>
              <span className="kpi-sub">
                Shared: {overviewData?.shared_relationships ?? "—"} · Company:{" "}
                {overviewData?.company_relationships ?? "0"}
              </span>
            </div>

            <div className="graph-analytics-kpi-card">
              <span className="kpi-title">Knowledge Hubs</span>
              <span className="kpi-val">
                {overviewData?.top_connected_entities?.length ?? 0}
              </span>
              <span className="kpi-sub">Core high-degree organizational entities</span>
            </div>

            <div className="graph-analytics-kpi-card">
              <span className="kpi-title">Isolated Entities</span>
              <span className="kpi-val">
                {overviewData?.isolated_entities?.length ?? 0}
              </span>
              <span className="kpi-sub">Entities with 0 active graph edges</span>
            </div>
          </div>

          <div className="graph-analytics-grid">
            <div className="graph-analytics-card">
              <h3>Entity Category Distribution</h3>
              {Array.isArray(overviewData?.entity_categories) &&
              overviewData.entity_categories.length > 0 ? (
                <div className="graph-dist-list">
                  {overviewData.entity_categories.map((catItem) => (
                    <div key={catItem.category} className="dist-bar-row">
                      <div className="dist-bar-header">
                        <span className="dist-label">{catItem.category}</span>
                        <span className="dist-value">
                          {catItem.count} ({catItem.percentage}%)
                        </span>
                      </div>
                      <div className="dist-bar-track">
                        <div
                          className="dist-bar-fill"
                          style={{ width: `${Math.min(100, Math.max(2, catItem.percentage))}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="graph-analytics-empty">No category distribution available.</p>
              )}
            </div>

            <div className="graph-analytics-card">
              <h3>Relationship Type Distribution</h3>
              {Array.isArray(overviewData?.relationship_types) &&
              overviewData.relationship_types.length > 0 ? (
                <div className="graph-dist-list">
                  {overviewData.relationship_types.map((relItem) => (
                    <div key={relItem.relationship} className="dist-bar-row">
                      <div className="dist-bar-header">
                        <span className="dist-label">{relItem.relationship}</span>
                        <span className="dist-value">
                          {relItem.count} ({relItem.percentage}%)
                        </span>
                      </div>
                      <div className="dist-bar-track">
                        <div
                          className="dist-bar-fill rel-bar"
                          style={{ width: `${Math.min(100, Math.max(2, relItem.percentage))}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="graph-analytics-empty">No relationship type distribution available.</p>
              )}
            </div>
          </div>

          <div className="graph-analytics-card">
            <h3>Top 10 Most Connected Knowledge Hubs</h3>
            {Array.isArray(overviewData?.top_connected_entities) &&
            overviewData.top_connected_entities.length > 0 ? (
              <div className="graph-hubs-table-wrapper">
                <table className="graph-hubs-table">
                  <thead>
                    <tr>
                      <th>Rank</th>
                      <th>Entity ID</th>
                      <th>Name</th>
                      <th>Category</th>
                      <th>In-Degree</th>
                      <th>Out-Degree</th>
                      <th>Total Connections</th>
                      <th>Provenance</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overviewData.top_connected_entities.map((hub, idx) => (
                      <tr key={hub.entity_id || hub.canonical_name}>
                        <td>
                          <span className="hub-rank-badge">#{idx + 1}</span>
                        </td>
                        <td>
                          <code>{hub.entity_id}</code>
                        </td>
                        <td>
                          <strong>{hub.canonical_name}</strong>
                        </td>
                        <td>
                          <span className="graph-type">{hub.category}</span>
                        </td>
                        <td>{hub.in_degree}</td>
                        <td>{hub.out_degree}</td>
                        <td>
                          <strong>{hub.total_degree}</strong>
                        </td>
                        <td>
                          <span
                            className={`graph-prov-badge ${
                              hub.provenance === "company_uploaded" ? "company" : "shared"
                            }`}
                          >
                            {hub.provenance === "company_uploaded"
                              ? "Company"
                              : "Shared"}
                          </span>
                        </td>
                        <td>
                          <button
                            type="button"
                            className="graph-chip-action focus-hub-btn"
                            onClick={() => focusEntity(hub.entity_id || hub.canonical_name)}
                          >
                            Focus in Explorer
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="graph-analytics-empty">No hub entities found.</p>
            )}
          </div>

          {Array.isArray(overviewData?.isolated_entities) &&
            overviewData.isolated_entities.length > 0 && (
              <div className="graph-analytics-card">
                <h3>Isolated Entities ({overviewData.isolated_entities.length})</h3>
                <p className="graph-analytics-sub">
                  These entities exist in the knowledge store but have no active relationships.
                </p>
                <div className="graph-isolated-grid">
                  {overviewData.isolated_entities.map((iso) => (
                    <div key={iso.entity_id || iso.canonical_name} className="graph-isolated-item">
                      <div>
                        <strong>{iso.canonical_name}</strong>
                        <code>{iso.entity_id}</code>
                      </div>
                      <div className="graph-badge-row">
                        <span className="graph-type">{iso.category}</span>
                        <span
                          className={`graph-prov-badge ${
                            iso.provenance === "company_uploaded" ? "company" : "shared"
                          }`}
                        >
                          {iso.provenance === "company_uploaded" ? "Company" : "Shared"}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
        </div>
      )}
    </section>
  );
}


// ============================================================
// EXPERTS
// ============================================================


function Experts() {
  const [experts, setExperts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [searchTerm, setSearchTerm] = useState("");
  const [roleFilter, setRoleFilter] = useState("All");
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    let active = true;

    apiRequest("/experts")
      .then((data) => {
        if (active) {
          setExperts(Array.isArray(data.experts) ? data.experts : []);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(err.message || "Unable to load Experts.");
          setExperts([]);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [reloadToken]);

  function reloadExperts() {
    setLoading(true);
    setError("");
    setReloadToken((value) => value + 1);
  }

  const baseRoles = [
    "Document Owner",
    "Contact",
    "Reviewer",
    "Escalation Owner",
  ];
  const dynamicRoles = Array.from(
    new Set(
      experts.flatMap((expert) => [
        expert.role,
        ...(expert.roles || []),
        ...(Array.isArray(expert.evidence) ? expert.evidence.map((ev) => ev.role) : []),
      ]).filter(Boolean),
    ),
  );
  const roleOptions = [
    ...baseRoles,
    ...dynamicRoles.filter((r) => !baseRoles.includes(r)),
  ];

  const filteredExperts = experts.filter((expert) => {
    const query = searchTerm.trim().toLowerCase();

    const evidenceRecords = Array.isArray(expert.evidence)
      ? expert.evidence
      : expert.evidence
        ? [expert.evidence]
        : [];

    const name =
      expert.name ||
      expert.person_name ||
      expert.person ||
      "";

    const searchableText = [
      name,
      expert.role,
      expert.entity_id,
      expert.entity_type,
      ...(expert.roles || []),
      ...evidenceRecords.flatMap((item) => [
        item.document_title,
        item.role,
        item.source_type,
        item.context,
        item.doc_id,
        item.chunk_id,
        item.relationship_id,
      ]),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();

    const matchesSearch = searchableText.includes(query);

    const roles = [
      expert.role,
      ...(expert.roles || []),
      ...evidenceRecords.map((item) => item.role),
    ].filter(Boolean);

    const matchesRole =
      roleFilter === "All" || roles.includes(roleFilter);

    return matchesSearch && matchesRole;
  });

  return (
    <section className="experts-page">
      <div className="page-heading">
        <p className="eyebrow">COMPANY KNOWLEDGE</p>
        <h1>Experts</h1>
        <p className="page-description">
          People, ownership roles, and verified Knowledge Graph references identified in enterprise documents.
        </p>
      </div>

      <div className="graph-notice">
        <strong>Evidence-based extraction</strong>
        <span>
          Combines document role extraction with ACCEPT-verified Knowledge Graph ownership facts.
          Quarantined REVIEW entries are excluded from runtime answers.
        </span>
      </div>

      {loading && (
        <div className="feedback-panel">
          <h3>Finding people references</h3>
          <p>Loading records extracted from enterprise documents.</p>
          <div className="loading-bar" />
        </div>
      )}

      {error && !loading && (
        <div className="feedback-panel error-panel">
          <h3>Unable to load Experts</h3>
          <p>{error}</p>
          <button type="button" className="decision-retry" onClick={reloadExperts}>
            Try again
          </button>
        </div>
      )}

      {!loading && !error && (
        <>
          <div className="experts-toolbar">
            <input
              type="text"
              aria-label="Search experts or documents"
              placeholder="Search people, teams, or documents..."
              value={searchTerm}
              onChange={(event) => setSearchTerm(event.target.value)}
            />

            <select
              aria-label="Filter experts by role"
              value={roleFilter}
              onChange={(event) => setRoleFilter(event.target.value)}
            >
              <option value="All">All Roles</option>
              {roleOptions.map((roleOpt) => (
                <option key={roleOpt} value={roleOpt}>
                  {roleOpt}
                </option>
              ))}
            </select>

            <button
              type="button"
              onClick={() => {
                setSearchTerm("");
                setRoleFilter("All");
              }}
            >
              Clear
            </button>

            <button type="button" onClick={reloadExperts}>
              ↻ Refresh
            </button>
          </div>

          <p className="experts-result-count">
            Showing {filteredExperts.length} of {experts.length} experts &amp; owners
          </p>

          <div className="graph-stats">
            <div>
              <strong>{experts.length}</strong>
              <span>People &amp; KG owners</span>
            </div>
            <div>
              <strong>{experts.filter((e) => e.kg_verified).length}</strong>
              <span>KG-verified (ACCEPT)</span>
            </div>
          </div>

          {experts.length === 0 ? (
            <div className="placeholder-panel">
              <h2>No expert records returned</h2>
              <p>The backend returned zero expert or ownership references.</p>
            </div>
          ) : filteredExperts.length === 0 ? (
            <div className="placeholder-panel">
              <h2>No matching people found</h2>
              <p>
                Try another name, document title or role.
              </p>
            </div>
          ) : (
            <div className="overview-grid">
              {filteredExperts.map((expert, index) => {
                const evidenceRecords = Array.isArray(expert.evidence)
                  ? expert.evidence
                  : expert.evidence
                    ? [expert.evidence]
                    : [];

                const name =
                  expert.name ||
                  expert.person_name ||
                  expert.person ||
                  "Unnamed person";

                const firstEvidence = evidenceRecords[0] || {};

                const role =
                  expert.role ||
                  (expert.roles || []).join(", ") ||
                  firstEvidence.role ||
                  "Role not specified";

                return (
                  <article
                    className="placeholder-panel"
                    key={`${name}-${index}`}
                  >
                    <span className="placeholder-label">
                      {role}
                    </span>

                    <h2>
                      {name}
                      {expert.kg_verified && (
                        <span className="kg-verified-pill">
                          KG Verified ({expert.validation_status || "ACCEPT"})
                        </span>
                      )}
                    </h2>

                    <p>
                      <strong>Evidence records:</strong>{" "}
                      {evidenceRecords.length}
                      {expert.entity_id ? ` · Entity ${expert.entity_id}` : ""}
                    </p>

                    {evidenceRecords.map((item, evidenceIndex) => (
                      <details
                        className="evidence-item"
                        key={evidenceIndex}
                      >
                        <summary>
                          {item.document_title || "Source document"}
                        </summary>

                        <p>
                          <strong>Role:</strong>{" "}
                          {item.role || "Not specified"}
                        </p>

                        <p>
                          <strong>Source:</strong>{" "}
                          {item.source_type || "Not specified"}
                        </p>

                        {item.doc_id && (
                          <p>
                            <strong>Document ID:</strong> {item.doc_id}
                          </p>
                        )}

                        {item.chunk_id && (
                          <p>
                            <strong>Chunk ID:</strong> {item.chunk_id}
                          </p>
                        )}

                        {item.relationship_id && (
                          <p>
                            <strong>Relationship ID:</strong> {item.relationship_id} (
                            {item.validation_status || "ACCEPT"})
                          </p>
                        )}

                        <p>
                          <strong>Context:</strong>{" "}
                          {typeof item.context === "string"
                            ? item.context
                            : "No context available."}
                        </p>
                      </details>
                    ))}
                  </article>
                );
              })}
            </div>
          )}
        </>
      )}
    </section>
  );
}

  

// ============================================================
// DECISIONS
// ============================================================

function getDecisionEventType(record) {
  // Classify the actual event description first. The title is only a
  // fallback because it may mention later follow-ups unrelated to this event.
  const eventText = [
    record.decision,
    record.approval,
  ].filter(Boolean).join(" ").toLowerCase();

  const titleText = (record.title || "").toLowerCase();
  const text = eventText || titleText;

  // Give explicit completed actions priority over incidental words such as
  // "requested" in phrases like "requested follow-up".
  if (/\b(notified|notification|acknowledged receipt|customer acknowledged)\b/.test(text)) return "Notified";
  if (/\b(approved|goodwill credit approved|approval granted|sign-off|signed off)\b/.test(text)) return "Approval recorded";
  if (/\b(published|publication)\b/.test(text)) return "Published";
  if (/\b(review completed|reviewed|architecture review|review)\b/.test(text)) return "Reviewed";
  if (/\b(draft created|drafted|draft)\b/.test(text)) return "Draft";
  if (/\b(requested|request|seeks approval|approval requested)\b/.test(text)) return "Requested";
  if (/\b(chose|selected|final decision|decided)\b/.test(text)) return "Decision recorded";
  return "Recorded event";
}

function Decisions() {
  const [decisions, setDecisions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [searchTerm, setSearchTerm] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("All");
  const [eventFilter, setEventFilter] = useState("All");
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    let active = true;

    apiRequest("/decisions")
      .then((data) => {
        if (active) {
          setDecisions(Array.isArray(data.decisions) ? data.decisions : []);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(err.message || "Unable to load decision records.");
          setDecisions([]);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [reloadToken]);

  function loadDecisions() {
    setLoading(true);
    setError("");
    setReloadToken((value) => value + 1);
  }

  const categories = [
    "All",
    ...new Set(decisions.map((item) => item.category).filter(Boolean)),
  ];

  const eventTypes = [
    "All",
    ...new Set(decisions.map(getDecisionEventType)),
  ];

  const filteredDecisions = decisions.filter((item) => {
    const searchable = [
      item.title,
      item.decision,
      item.date,
      item.category,
      item.approval,
      item.source_type,
      item.doc_id,
    ].filter(Boolean).join(" ").toLowerCase();

    return (
      searchable.includes(searchTerm.trim().toLowerCase()) &&
      (categoryFilter === "All" || item.category === categoryFilter) &&
      (eventFilter === "All" || getDecisionEventType(item) === eventFilter)
    );
  });

  const uniqueDocuments = new Set(decisions.map((item) => item.doc_id).filter(Boolean)).size;
  const approvals = decisions.filter((item) =>
    getDecisionEventType(item) === "Approval recorded"
  ).length;
  const technicalChoices = decisions.filter((item) =>
    getDecisionEventType(item) === "Decision recorded"
  ).length;

  return (
    <section className="decisions-page">
      <style>{`
        .decisions-page { width: 100%; color: #292326; }\n        .decisions-page .page-heading h1 { color: #292326 !important; opacity: 1 !important; }
        .decisions-notice { margin: 22px 0; }
        .decisions-stats { grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); }
        .decisions-toolbar { display: grid; grid-template-columns: minmax(220px, 2fr) repeat(2, minmax(150px, 1fr)) auto; gap: 10px; margin: 22px 0 12px; }
        .decisions-toolbar input, .decisions-toolbar select { width: 100%; min-width: 0; padding: 12px 14px; border: 1px solid #e5dce0; border-radius: 9px; background: #fff; color: #292326; font: inherit; }
        .decision-clear, .decision-refresh, .decision-retry { border: 1px solid #e5dce0; border-radius: 9px; padding: 10px 14px; background: #fff; color: #6d1f35; font: inherit; cursor: pointer; }
        .decisions-list-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 14px 0; color: #777078; font-size: 13px; }
        .decisions-list { display: grid; gap: 14px; }
        .decision-card { padding: 20px; border: 1px solid #e9e1e4; border-radius: 12px; background: #fff; box-shadow: 0 4px 14px #32101b08; }
        .decision-card-top { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
        .decision-event-badge { display: inline-flex; padding: 5px 10px; border-radius: 20px; background: #f6edf0; color: #6d1f35; font-size: 11px; font-weight: 700; letter-spacing: .04em; }
        .decision-date { color: #817981; font-size: 12px; }
        .decision-card h2 { margin: 0 0 9px; color: #292326; font-size: 18px; line-height: 1.4; }
        .decision-summary { margin: 0; color: #5f5860; line-height: 1.65; white-space: pre-wrap; }
        .decision-metadata { display: flex; flex-wrap: wrap; gap: 7px; margin: 14px 0; }
        .decision-metadata span { padding: 5px 8px; border-radius: 6px; background: #f7f5f5; color: #716970; font-size: 11px; }
        .decision-approval { padding: 11px 13px; border-left: 3px solid #9c7180; background: #fbf8f9; color: #5f5860; font-size: 13px; line-height: 1.6; }
        .decision-evidence { margin-top: 12px; padding-top: 11px; border-top: 1px solid #eee8eb; }
        .decision-evidence summary { color: #6d1f35; cursor: pointer; font-size: 13px; font-weight: 600; }
        .decision-evidence p { color: #716970; font-size: 13px; line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
        @media (max-width: 760px) {
          .decisions-toolbar { grid-template-columns: 1fr; }
          .decision-card { padding: 16px; }
          .decision-card-top { align-items: flex-start; flex-direction: column; }
        }
      `}</style>
      <div className="page-heading">
        <p className="eyebrow">COMPANY KNOWLEDGE</p>
        <h1>Decisions</h1>
        <p className="page-description">
          Explore decision records, approvals, and the events documented around them.
        </p>
      </div>

      <div className="graph-notice decisions-notice">
        <strong>Evidence-based decision history</strong>
        <span>
          Records may include drafts, requests, reviews, approvals, and publication
          events. Event labels describe what the source says; they do not imply that
          every record is a final approved decision.
        </span>
      </div>

      {loading && (
        <div className="feedback-panel">
          <h3>Loading decision records</h3>
          <p>Retrieving decisions and supporting evidence from MEMORA.</p>
          <div className="loading-bar" />
        </div>
      )}

      {error && !loading && (
        <div className="feedback-panel error-panel">
          <h3>Unable to load Decisions</h3>
          <p>{error}</p>
          <button type="button" className="decision-retry" onClick={loadDecisions}>
            Try again
          </button>
        </div>
      )}

      {!loading && !error && (
        <>
          <div className="graph-stats decisions-stats">
            <div>
              <strong>{decisions.length}</strong>
              <span>Decision events</span>
            </div>
            <div>
              <strong>{uniqueDocuments}</strong>
              <span>Source documents</span>
            </div>
            <div>
              <strong>{approvals}</strong>
              <span>Approval-related records</span>
            </div>
            <div>
              <strong>{technicalChoices}</strong>
              <span>Recorded choices</span>
            </div>
          </div>

          <div className="decisions-toolbar">
            <input
              type="search"
              aria-label="Search decisions"
              placeholder="Search decisions, documents or evidence..."
              value={searchTerm}
              onChange={(event) => setSearchTerm(event.target.value)}
            />

            <select
              aria-label="Filter decisions by category"
              value={categoryFilter}
              onChange={(event) => setCategoryFilter(event.target.value)}
            >
              {categories.map((category) => (
                <option key={category} value={category}>
                  {category === "All" ? "All categories" : category}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter decisions by event type"
              value={eventFilter}
              onChange={(event) => setEventFilter(event.target.value)}
            >
              {eventTypes.map((eventType) => (
                <option key={eventType} value={eventType}>
                  {eventType === "All" ? "All event types" : eventType}
                </option>
              ))}
            </select>

            <button
              type="button"
              className="decision-clear"
              onClick={() => {
                setSearchTerm("");
                setCategoryFilter("All");
                setEventFilter("All");
              }}
            >
              Clear
            </button>
          </div>

          <div className="decisions-list-heading">
            <p>
              Showing <strong>{filteredDecisions.length}</strong> of{" "}
              <strong>{decisions.length}</strong> records
            </p>
            <button type="button" className="decision-refresh" onClick={loadDecisions}>
              ↻ Refresh
            </button>
          </div>

          {filteredDecisions.length === 0 ? (
            <div className="placeholder-panel">
              <h2>No matching decision records</h2>
              <p>Try a different search term or filter.</p>
            </div>
          ) : (
            <div className="decisions-list">
              {filteredDecisions.map((item, index) => {
                const eventType = getDecisionEventType(item);
                const evidenceText = Array.isArray(item.evidence)
                  ? item.evidence.join("\n\n")
                  : item.evidence;

                return (
                  <article
                    className="decision-card"
                    key={item.id || `${item.doc_id || item.title}-${item.date}-${index}`}
                  >
                    <div className="decision-card-top">
                      <span className="decision-event-badge">{eventType}</span>
                      <span className="decision-date">{item.date || "Date not specified"}</span>
                    </div>

                    <h2>{item.title || "Untitled decision record"}</h2>
                    <p className="decision-summary">
                      {item.decision || "No decision description was extracted."}
                    </p>

                    <div className="decision-metadata">
                      {item.category && <span>{item.category}</span>}
                      {item.status && <span>Status: {item.status}</span>}
                      {item.source_type && <span>{item.source_type}</span>}
                      {item.doc_id && <span>Document: {item.doc_id}</span>}
                      {item.chunk_id && <span>Chunk: {item.chunk_id}</span>}
                    </div>

                    {item.rationale && (
                      <p className="decision-approval">
                        <strong>Rationale:</strong> {item.rationale}
                      </p>
                    )}

                    {item.approval && (
                      <p className="decision-approval">
                        <strong>Approval evidence:</strong> {item.approval}
                      </p>
                    )}

                    {(evidenceText || item.source_type || item.doc_id || item.chunk_id) && (
                      <details className="decision-evidence">
                        <summary>View source evidence</summary>
                        {evidenceText && <p>{evidenceText}</p>}
                        {item.source_type && (
                          <p><strong>Source type:</strong> {item.source_type}</p>
                        )}
                        {item.doc_id && (
                          <p><strong>Document ID:</strong> {item.doc_id}</p>
                        )}
                        {item.chunk_id && (
                          <p><strong>Chunk ID:</strong> {item.chunk_id}</p>
                        )}
                      </details>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </>
      )}
    </section>
  );
}


// ============================================================
// RISKS
// ============================================================

const RISKS_PAGE_SIZE = 40;

function Risks() {
  const [risks, setRisks] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [searchTerm, setSearchTerm] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("All");
  const [priorityFilter, setPriorityFilter] = useState("All");
  const [visibleCount, setVisibleCount] = useState(RISKS_PAGE_SIZE);
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    let active = true;

    apiRequest("/risks")
      .then((data) => {
        if (active) {
          setRisks(Array.isArray(data.risks) ? data.risks : []);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(err.message || "Unable to load risk records.");
          setRisks([]);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [reloadToken]);

  function loadRisks() {
    setLoading(true);
    setError("");
    setVisibleCount(RISKS_PAGE_SIZE);
    setReloadToken((value) => value + 1);
  }

  const categories = useMemo(
    () => ["All", ...new Set(risks.map((item) => item.category).filter(Boolean))],
    [risks],
  );

  const indexedRisks = useMemo(
    () =>
      risks.map((item) => ({
        item,
        searchable: [
          item.id,
          item.risk_id,
          item.title,
          item.name,
          item.description,
          item.risk,
          item.category,
          item.severity,
          item.status,
          item.mitigation,
          item.owner,
          item.source_type,
          item.doc_id,
          item.evidence,
        ]
          .map((value) => {
            if (Array.isArray(value)) return value.join(" ");
            if (value && typeof value === "object") return JSON.stringify(value);
            return value || "";
          })
          .join(" ")
          .toLowerCase(),
      })),
    [risks],
  );

  const filteredRisks = useMemo(() => {
    const normalizedQuery = searchTerm.trim().toLowerCase();
    return indexedRisks
      .filter(({ item, searchable }) => (
        (!normalizedQuery || searchable.includes(normalizedQuery)) &&
        (categoryFilter === "All" || item.category === categoryFilter) &&
        (priorityFilter === "All" || item.priority_level === priorityFilter)
      ))
      .map(({ item }) => item);
  }, [indexedRisks, searchTerm, categoryFilter, priorityFilter]);

  const visibleRisks = useMemo(
    () => filteredRisks.slice(0, visibleCount),
    [filteredRisks, visibleCount],
  );

  const documentedCount = useMemo(
    () => risks.filter((item) => /documented|potential/i.test(String(item.status || ""))).length,
    [risks],
  );

  const criticalCount = useMemo(
    () => risks.filter((item) => item.priority_level === "Critical").length,
    [risks],
  );

  return (
    <section className="risks-page">
      <style>{`
        .risks-page { width: 100%; color: #292326; }
        .risks-page .page-heading h1 { color: #292326 !important; opacity: 1 !important; }
        .risks-toolbar { display: grid; grid-template-columns: minmax(220px, 2fr) minmax(150px, 1fr) minmax(150px, 1fr) auto; gap: 10px; margin: 22px 0 12px; }
        .risks-toolbar input, .risks-toolbar select { width: 100%; min-width: 0; padding: 12px 14px; border: 1px solid #e5dce0; border-radius: 9px; background: #fff; color: #292326; font: inherit; }
        .risk-card { padding: 20px; border: 1px solid #e9e1e4; border-radius: 12px; background: #fff; box-shadow: 0 4px 14px #32101b08; }
        .risks-list { display: grid; gap: 13px; }
        .risk-card-top { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
        .risk-tag { display: inline-flex; padding: 5px 9px; border-radius: 20px; background: #f6edf0; color: #6d1f35; font-size: 11px; font-weight: 700; }
        .risk-id { color: #817981; font-size: 12px; }
        .risk-priority { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin: 12px 0; padding: 12px; border: 1px solid #eee5e8; border-radius: 9px; background: #fcfafb; }
        .risk-score { color: #6d1f35; font-size: 22px; font-weight: 800; }
        .risk-level { padding: 5px 9px; border-radius: 20px; background: #f6edf0; color: #6d1f35; font-size: 11px; font-weight: 700; }
        .risk-score-details { margin-top: 8px; color: #716970; font-size: 12px; line-height: 1.6; }
        .risk-score-details summary { color: #6d1f35; cursor: pointer; font-weight: 600; }
        .risk-card h2 { margin: 0 0 9px; color: #292326; font-size: 17px; line-height: 1.45; }
        .risk-description { margin: 0; color: #5f5860; line-height: 1.65; white-space: pre-wrap; }
        .risk-meta { display: flex; flex-wrap: wrap; gap: 7px; margin: 13px 0; }
        .risk-meta span { padding: 5px 8px; border-radius: 6px; background: #f7f5f5; color: #716970; font-size: 11px; }
        .risk-evidence { margin-top: 12px; padding-top: 11px; border-top: 1px solid #eee8eb; }
        .risk-evidence summary { color: #6d1f35; cursor: pointer; font-size: 13px; font-weight: 600; }
        .risk-evidence p { color: #716970; font-size: 13px; line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
        .risk-refresh { border: 1px solid #e5dce0; border-radius: 9px; padding: 10px 14px; background: #fff; color: #6d1f35; font: inherit; cursor: pointer; }
        .risks-pagination { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-top: 16px; padding: 14px 16px; border: 1px solid #e9e1e4; border-radius: 12px; background: #fcfafb; color: #5f5860; font-size: 13px; }
        .risks-pagination-actions { display: flex; gap: 8px; flex-wrap: wrap; }
        @media (max-width: 760px) { .risks-toolbar { grid-template-columns: 1fr; } .risk-card { padding: 16px; } }
      `}</style>

      <div className="page-heading">
        <p className="eyebrow">COMPANY KNOWLEDGE</p>
        <h1>Risks</h1>
        <p className="page-description">
          Explore potential risk signals and supporting references identified in enterprise documents.
        </p>
      </div>

      <div className="graph-notice">
        <strong>Documented risk references</strong>
        <span>
          These records are extracted from the indexed dataset. Priority scores are heuristic triage indicators based on source wording, not probabilities or ML predictions. They do not confirm that an issue is currently active.
        </span>
      </div>

      {loading && (
        <div className="feedback-panel">
          <h3>Loading risk records</h3>
          <p>Retrieving potential risks and supporting references from MEMORA.</p>
          <div className="loading-bar" />
        </div>
      )}

      {error && !loading && (
        <div className="feedback-panel error-panel">
          <h3>Unable to load Risks</h3>
          <p>{error}</p>
          <button type="button" className="risk-refresh" onClick={loadRisks}>Try again</button>
        </div>
      )}

      {!loading && !error && (
        <>
          <div className="graph-stats">
            <div><strong>{risks.length}</strong><span>Risk references</span></div>
            <div><strong>{categories.length - 1}</strong><span>Risk categories</span></div>
            <div><strong>{documentedCount}</strong><span>Documented / potential</span></div>
            <div><strong>{criticalCount}</strong><span>Critical priority</span></div>
          </div>

          <div className="risks-toolbar">
            <input
              type="search"
              aria-label="Search risks"
              placeholder="Search risks, descriptions or evidence..."
              value={searchTerm}
              onChange={(event) => {
                setSearchTerm(event.target.value);
                setVisibleCount(RISKS_PAGE_SIZE);
              }}
            />
            <select
              aria-label="Filter risks by priority"
              value={priorityFilter}
              onChange={(event) => {
                setPriorityFilter(event.target.value);
                setVisibleCount(RISKS_PAGE_SIZE);
              }}
            >
              {(["All", "Critical", "High", "Medium", "Low"]).map((level) => (
                <option key={level} value={level}>
                  {level === "All" ? "All priorities" : `${level} priority`}
                </option>
              ))}
            </select>
            <select
              aria-label="Filter risks by category"
              value={categoryFilter}
              onChange={(event) => {
                setCategoryFilter(event.target.value);
                setVisibleCount(RISKS_PAGE_SIZE);
              }}
            >
              {categories.map((category) => (
                <option key={category} value={category}>
                  {category === "All" ? "All categories" : category}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="risk-refresh"
              onClick={() => {
                setSearchTerm("");
                setCategoryFilter("All");
                setPriorityFilter("All");
                setVisibleCount(RISKS_PAGE_SIZE);
              }}
            >
              Clear
            </button>
          </div>

          <div className="decisions-list-heading">
            <p>
              Showing <strong>{visibleRisks.length}</strong> of <strong>{filteredRisks.length}</strong> matching
              {filteredRisks.length !== risks.length ? ` (${risks.length} total)` : ""} records
            </p>
            <button type="button" className="risk-refresh" onClick={loadRisks}>↻ Refresh</button>
          </div>

          {filteredRisks.length === 0 ? (
            <div className="placeholder-panel">
              <h2>No matching risk records</h2>
              <p>Try another search term or category.</p>
            </div>
          ) : (
            <>
              <div className="risks-list">
                {visibleRisks.map((item, index) => {
                  const id = item.id || item.risk_id || `RISK-${String(index + 1).padStart(4, "0")}`;
                  const title = item.title || item.name || item.risk_title || item.risk || "Potential risk";
                  const description = item.description || item.trigger || item.condition || item.summary || (typeof item.risk === "string" ? item.risk : "");
                  const evidence = Array.isArray(item.evidence)
                    ? item.evidence.map((entry) => typeof entry === "string" ? entry : JSON.stringify(entry, null, 2)).join("\n\n")
                    : typeof item.evidence === "string" ? item.evidence : "";
                  const rawExtra = item.mitigation || item.response || item.recommendation || "";
                  const extra = Array.isArray(rawExtra)
                    ? rawExtra.filter(Boolean).join(" · ")
                    : rawExtra;
                  const impactText = Array.isArray(item.impact)
                    ? item.impact.filter(Boolean).join(" · ")
                    : item.impact || "";

                  return (
                    <article className="risk-card" key={id}>
                      <div className="risk-card-top">
                        <span className="risk-tag">{item.category || "Uncategorized"}</span>
                        <span className="risk-id">{id}</span>
                      </div>
                      <h2>{title}</h2>
                      {description && <p className="risk-description">{description}</p>}
                      {Number.isFinite(Number(item.priority_score)) && (
                        <div className="risk-priority">
                          <span className="risk-score">{item.priority_score}/100</span>
                          <span className="risk-level">{item.priority_level || "Unclassified"} priority</span>
                          <details className="risk-score-details">
                            <summary>Why this priority?</summary>
                            <p>{item.priority_reason || "No scoring explanation supplied."}</p>
                            {item.score_breakdown && (
                              <p>
                                Severity: {item.score_breakdown.severity}/5 · Likelihood: {item.score_breakdown.likelihood}/5 · Knowledge impact: {item.score_breakdown.knowledge_impact}/5
                              </p>
                            )}
                            <p>{item.scoring_method || "Heuristic evidence-based triage."}</p>
                          </details>
                        </div>
                      )}
                      <div className="risk-meta">
                        {item.severity && <span>Severity: {item.severity}</span>}
                        {item.status && <span>Status: {item.status}</span>}
                        {item.owner && <span>Owner: {item.owner}</span>}
                        {item.source_type && <span>{item.source_type}</span>}
                        {item.doc_id && <span>Document: {item.doc_id}</span>}
                        {item.chunk_id && <span>Chunk: {item.chunk_id}</span>}
                      </div>
                      {impactText && <p className="decision-approval"><strong>Impact:</strong> {impactText}</p>}
                      {extra && <p className="decision-approval"><strong>Mitigation / response:</strong> {extra}</p>}
                      {(evidence || item.doc_id || item.chunk_id || item.source_type) && (
                        <details className="risk-evidence">
                          <summary>View source evidence</summary>
                          {evidence && <p>{evidence}</p>}
                          {item.source_type && <p><strong>Source type:</strong> {item.source_type}</p>}
                          {item.doc_id && <p><strong>Document ID:</strong> {item.doc_id}</p>}
                          {item.chunk_id && <p><strong>Chunk ID:</strong> {item.chunk_id}</p>}
                        </details>
                      )}
                    </article>
                  );
                })}
              </div>

              {filteredRisks.length > visibleRisks.length && (
                <div className="risks-pagination">
                  <span>
                    Showing {visibleRisks.length} of {filteredRisks.length} matching records
                  </span>
                  <div className="risks-pagination-actions">
                    <button
                      type="button"
                      className="risk-refresh"
                      onClick={() => setVisibleCount((prev) => prev + RISKS_PAGE_SIZE)}
                    >
                      Show {Math.min(RISKS_PAGE_SIZE, filteredRisks.length - visibleRisks.length)} more
                    </button>
                    <button
                      type="button"
                      className="risk-refresh"
                      onClick={() => setVisibleCount(filteredRisks.length)}
                    >
                      Show all ({filteredRisks.length})
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}



// ============================================================
// COMPANY SETTINGS
// ============================================================

function CompanySettings({ user, onUserUpdated }) {
  const role = (user.role || "").trim().toLowerCase();
  const isPlatformAdmin = Boolean(user.is_platform_admin || user.account_scope === "platform" || role === "superadmin");
  const isCompanyAdmin = role === "admin" && !isPlatformAdmin;
  const isAdmin = isCompanyAdmin;
  const [draftCompanyName, setDraftCompanyName] = useState(null);
  const [draftAdminName, setDraftAdminName] = useState(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const [invitations, setInvitations] = useState([]);
  const [loadingInvites, setLoadingInvites] = useState(isAdmin);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("member");
  const [inviting, setInviting] = useState(false);
  const [inviteError, setInviteError] = useState("");
  const [inviteSuccess, setInviteSuccess] = useState("");

  const [companyUsers, setCompanyUsers] = useState([]);
  const [loadingUsers, setLoadingUsers] = useState(isAdmin);
  const [userActionError, setUserActionError] = useState("");
  const [userActionSuccess, setUserActionSuccess] = useState("");
  const [userActionLoadingId, setUserActionLoadingId] = useState(null);

  useEffect(() => {
    if (!isAdmin) return;
    let active = true;
    apiRequest("/company/invitations")
      .then((data) => {
        if (active) setInvitations(data.invitations || []);
      })
      .catch((err) => {
        if (active) setInviteError(err.message || "Unable to load invitations.");
      })
      .finally(() => {
        if (active) setLoadingInvites(false);
      });

    apiRequest("/company/users")
      .then((data) => {
        if (active) setCompanyUsers(data.users || []);
      })
      .catch((err) => {
        if (active) setUserActionError(err.message || "Unable to load workspace members.");
      })
      .finally(() => {
        if (active) setLoadingUsers(false);
      });

    return () => {
      active = false;
    };
  }, [isAdmin]);

  if (isPlatformAdmin) {
    return (
      <section className="company-settings-page">
        <div className="page-heading">
          <p className="eyebrow">PLATFORM GOVERNANCE</p>
          <h1>Platform Administration</h1>
          <p className="page-description">You are authenticated with platform-level super administrator scope.</p>
        </div>
        <div className="settings-card" style={{ marginTop: 24, maxWidth: 640 }}>
          <div className="settings-kicker">PLATFORM SUPER ADMIN CONSOLE</div>
          <h2>Dedicated Platform Control Center</h2>
          <p>
            Ordinary company profile editing and employee invitation forms belong to individual tenant company workspaces.
            As the designated Platform Super Administrator, your administrative controls (managing workspaces, designating company administrators, user auditing, and platform analytics) are located in the dedicated Platform Control Center.
          </p>
          <div style={{ marginTop: 20 }}>
            <Link to="/platform" className="settings-primary" style={{ textDecoration: "none", display: "inline-block" }}>
              Open Platform Control Center →
            </Link>
          </div>
        </div>
      </section>
    );
  }

  const companyName = draftCompanyName ?? (user.company?.name || "");
  const adminName = draftAdminName ?? (user.name || "");

  async function saveProfile(event) {
    event.preventDefault();
    if (!isAdmin) return;
    setSaving(true);
    setError("");
    setSuccess("");
    try {
      const data = await apiRequest("/company/settings", {
        method: "PATCH",
        body: JSON.stringify({ company_name: companyName.trim(), admin_name: adminName.trim() }),
      });
      onUserUpdated(data.user);
      setDraftCompanyName(null);
      setDraftAdminName(null);
      setSuccess("Company profile updated successfully.");
    } catch (err) {
      setError(err.message || "Unable to update company settings.");
    } finally {
      setSaving(false);
    }
  }

  function resetForm() {
    setDraftCompanyName(null);
    setDraftAdminName(null);
    setError("");
    setSuccess("");
  }

  async function sendInvitation(event) {
    event.preventDefault();
    if (!isAdmin) return;
    setInviting(true);
    setInviteError("");
    setInviteSuccess("");
    try {
      const data = await apiRequest("/company/invitations", {
        method: "POST",
        body: JSON.stringify({
          email: inviteEmail.trim().toLowerCase(),
          role: inviteRole,
        }),
      });
      setInviteEmail("");
      setInviteRole("member");
      const deliveryNote = data.delivery_mode === "smtp"
        ? (data.message || "Invitation sent successfully via SMTP.")
        : `${data.message || "Invitation created."} Link logged to local development outbox (instance/dev_emails).`;
      setInviteSuccess(deliveryNote);
      if (data.invitation) {
        setInvitations((prev) => [
          data.invitation,
          ...prev.map((item) =>
            item.email === data.invitation.email && item.status === "pending"
              ? { ...item, status: "revoked" }
              : item
          ),
        ]);
      }
    } catch (err) {
      setInviteError(err.message || "Unable to send invitation.");
    } finally {
      setInviting(false);
    }
  }

  async function revokeInvitation(invitationId) {
    setInviteError("");
    setInviteSuccess("");
    try {
      const data = await apiRequest(`/company/invitations/${invitationId}`, {
        method: "DELETE",
      });
      setInvitations((prev) =>
        prev.map((item) => (item.id === invitationId ? data.invitation : item))
      );
      setInviteSuccess("Invitation revoked.");
    } catch (err) {
      setInviteError(err.message || "Unable to revoke invitation.");
    }
  }

  async function deactivateUser(targetUserId) {
    setUserActionError("");
    setUserActionSuccess("");
    setUserActionLoadingId(targetUserId);
    try {
      const data = await apiRequest(`/company/users/${targetUserId}/deactivate`, { method: "POST" });
      setCompanyUsers((prev) =>
        prev.map((u) => (u.id === targetUserId ? { ...u, is_active: false } : u))
      );
      setUserActionSuccess(data.message || "User deactivated and all active sessions revoked.");
    } catch (err) {
      setUserActionError(err.message || "Failed to deactivate user.");
    } finally {
      setUserActionLoadingId(null);
    }
  }

  async function activateUser(targetUserId) {
    setUserActionError("");
    setUserActionSuccess("");
    setUserActionLoadingId(targetUserId);
    try {
      const data = await apiRequest(`/company/users/${targetUserId}/activate`, { method: "POST" });
      setCompanyUsers((prev) =>
        prev.map((u) => (u.id === targetUserId ? { ...u, is_active: true } : u))
      );
      setUserActionSuccess(data.message || "User reactivated successfully.");
    } catch (err) {
      setUserActionError(err.message || "Failed to reactivate user.");
    } finally {
      setUserActionLoadingId(null);
    }
  }

  async function revokeSessions(targetUserId) {
    setUserActionError("");
    setUserActionSuccess("");
    setUserActionLoadingId(targetUserId);
    try {
      const data = await apiRequest(`/company/users/${targetUserId}/revoke-sessions`, { method: "POST" });
      setCompanyUsers((prev) =>
        prev.map((u) => (u.id === targetUserId ? { ...u, session_version: (u.session_version || 1) + 1 } : u))
      );
      setUserActionSuccess(data.message || "Active sessions revoked.");
    } catch (err) {
      setUserActionError(err.message || "Failed to revoke sessions.");
    } finally {
      setUserActionLoadingId(null);
    }
  }

  const changed = companyName.trim() !== (user.company?.name || "") || adminName.trim() !== (user.name || "");

  return (
    <section className="company-settings-page">
      <style>{`
        .company-settings-page { width:100%; color:#292326; }
        .company-settings-page .page-heading h1 { color:#292326 !important; opacity:1 !important; }
        .settings-grid { display:grid; grid-template-columns:minmax(0,1.5fr) minmax(260px,1fr); gap:18px; margin-top:24px; align-items:start; }
        .settings-card { background:#fff; border:1px solid #e9e1e4; border-radius:13px; padding:23px; box-shadow:0 4px 14px #32101b08; }
        .settings-card h2 { margin:0 0 7px; color:#292326; font-size:18px; }
        .settings-card > p { margin:0 0 20px; color:#777078; font-size:13px; line-height:1.6; }
        .settings-kicker { color:#8b344d; font-size:10px; font-weight:800; letter-spacing:.13em; margin-bottom:9px; }
        .settings-form { display:grid; gap:15px; }
        .settings-form label { display:grid; gap:7px; color:#514950; font-size:13px; font-weight:600; }
        .settings-form input,.settings-form select { width:100%; box-sizing:border-box; border:1px solid #e4dce0; border-radius:8px; padding:12px 13px; background:#fff; color:#292326; font:inherit; outline:none; }
        .settings-form input:focus,.settings-form select:focus { border-color:#8b344d; box-shadow:0 0 0 3px #8b344d16; }
        .settings-form input:disabled,.settings-form select:disabled { background:#f7f5f5; color:#777078; cursor:not-allowed; }
        .settings-actions { display:flex; gap:10px; flex-wrap:wrap; margin-top:5px; }
        .settings-primary,.settings-secondary { border:1px solid #6d1f35; border-radius:8px; padding:11px 16px; font:inherit; font-size:13px; font-weight:650; cursor:pointer; }
        .settings-primary { background:#6d1f35; color:#fff; }
        .settings-primary:disabled { opacity:.55; cursor:not-allowed; }
        .settings-secondary { background:#fff; color:#6d1f35; border-color:#e5dce0; }
        .settings-message { padding:11px 13px; border-radius:8px; font-size:13px; margin:0 0 14px; }
        .settings-error { background:#fff2f1; color:#9b2c26; border:1px solid #f0cfcc; }
        .settings-success { background:#f0f8f2; color:#27643b; border:1px solid #cfe6d5; }
        .settings-info-list { display:grid; gap:0; }
        .settings-info-row { display:flex; justify-content:space-between; gap:14px; padding:13px 0; border-bottom:1px solid #f0ebed; font-size:13px; }
        .settings-info-row:last-child { border-bottom:0; }
        .settings-info-row span { color:#817981; }
        .settings-info-row strong { color:#393238; text-align:right; overflow-wrap:anywhere; }
        .settings-note { margin-top:18px; padding:14px; border-radius:9px; background:#faf6f7; color:#716970; font-size:12px; line-height:1.65; }
        .invite-row { display:flex; justify-content:space-between; align-items:center; gap:12px; padding:12px 0; border-bottom:1px solid #f0ebed; font-size:13px; }
        .invite-row:last-child { border-bottom:0; }
        .invite-badge { display:inline-block; padding:3px 8px; border-radius:999px; font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:.05em; }
        .invite-badge.pending { background:#fff7e8; color:#9a5b13; }
        .invite-badge.accepted { background:#eef8f1; color:#27643b; }
        .invite-badge.revoked,.invite-badge.expired { background:#f4f1f2; color:#716970; }
        @media(max-width:800px) { .settings-grid { grid-template-columns:1fr; } .settings-card { padding:18px; } }
      `}</style>

      <div className="page-heading">
        <p className="eyebrow">WORKSPACE ADMINISTRATION</p>
        <h1>Company settings</h1>
        <p className="page-description">Manage your organization profile, workspace invitations, and account details.</p>
      </div>

      <div className="graph-notice">
        <strong>Workspace administration</strong>
        <span>
          {isPlatformAdmin
            ? "Platform Super Administrator console: you hold platform-wide authorization to oversee companies, designate company administrators, and manage platform access."
            : (isAdmin
                ? "Update organization profile settings and manage teammate invitations for your workspace."
                : "Organization profile edits and teammate invitations require an administrator role.")}
        </span>
      </div>

      <div className="settings-grid">
        <div style={{display:"grid",gap:18}}>
          <article className="settings-card">
            <div className="settings-kicker">ORGANIZATION PROFILE</div>
            <h2>Company information</h2>
            <p>These details identify your MEMORA workspace.</p>
            {error && <div className="settings-message settings-error" role="alert">{error}</div>}
            {success && <div className="settings-message settings-success" role="status">{success}</div>}
            <form className="settings-form" onSubmit={saveProfile}>
              <label>Company name<input value={companyName} onChange={(event) => setDraftCompanyName(event.target.value)} maxLength={160} disabled={!isAdmin} required /></label>
              <label>Display name<input value={adminName} onChange={(event) => setDraftAdminName(event.target.value)} maxLength={120} disabled={!isAdmin} required /></label>
              <label>Login email<input value={user.email || ""} disabled readOnly /><small style={{color:"#817981",fontWeight:400}}>Used to sign in to this workspace.</small></label>
              {isAdmin && (
                <div className="settings-actions">
                  <button className="settings-primary" type="submit" disabled={saving || !changed}>{saving ? "Saving changes..." : "Save changes"}</button>
                  <button className="settings-secondary" type="button" onClick={resetForm} disabled={saving || !changed}>Discard</button>
                </div>
              )}
            </form>
          </article>

          {isAdmin && (
            <>
              <article className="settings-card">
              <div className="settings-kicker">TEAM ACCESS</div>
              <h2>Team invitations</h2>
              <p>Invite teammates to join {user.company?.name || "your workspace"}. Invitations expire after 72 hours and can only be accepted once.</p>
              {inviteError && <div className="settings-message settings-error" role="alert">{inviteError}</div>}
              {inviteSuccess && <div className="settings-message settings-success" role="status">{inviteSuccess}</div>}

              <form className="settings-form" onSubmit={sendInvitation}>
                <label>
                  Teammate email
                  <input
                    type="email"
                    value={inviteEmail}
                    onChange={(event) => setInviteEmail(event.target.value)}
                    placeholder="teammate@company.com"
                    required
                  />
                </label>
                <label>
                  Assigned role
                  <select value={inviteRole} onChange={(event) => setInviteRole(event.target.value)}>
                    <option value="member">Member (standard workspace access)</option>
                    <option value="admin">Administrator (workspace &amp; team management)</option>
                  </select>
                </label>
                <div className="settings-actions">
                  <button className="settings-primary" type="submit" disabled={inviting || !inviteEmail.trim()}>
                    {inviting ? "Sending invitation..." : "Send invitation"}
                  </button>
                </div>
              </form>

              <div style={{marginTop:22}}>
                <div className="settings-kicker">RECENT INVITATIONS</div>
                {loadingInvites && <p style={{fontSize:13,color:"#777078"}}>Loading invitations...</p>}
                {!loadingInvites && invitations.length === 0 && (
                  <p style={{fontSize:13,color:"#777078"}}>No invitations sent yet.</p>
                )}
                {!loadingInvites && invitations.map((inv) => (
                  <div className="invite-row" key={inv.id}>
                    <div>
                      <strong style={{display:"block",color:"#292326"}}>{inv.email}</strong>
                      <span style={{fontSize:12,color:"#777078"}}>
                        Role: {inv.role}
                        {inv.expires_at ? ` · Expires ${new Date(inv.expires_at).toLocaleDateString()}` : ""}
                      </span>
                    </div>
                    <div style={{display:"flex",alignItems:"center",gap:10}}>
                      <span className={`invite-badge ${inv.status}`}>{inv.status}</span>
                      {inv.status === "pending" && (
                        <button
                          type="button"
                          className="settings-secondary"
                          style={{padding:"6px 10px",fontSize:12}}
                          onClick={() => revokeInvitation(inv.id)}
                        >
                          Revoke
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </article>

            <article className="settings-card">
              <div className="settings-kicker">TEAM ROSTER &amp; ACCESS CONTROL</div>
              <h2>Workspace Team Members</h2>
              <p>View team members in your company workspace, manage activation status, and revoke sessions.</p>
              {userActionError && <div className="settings-message settings-error" role="alert">{userActionError}</div>}
              {userActionSuccess && <div className="settings-message settings-success" role="status">{userActionSuccess}</div>}

              {loadingUsers && <p style={{fontSize:13,color:"#777078"}}>Loading workspace members...</p>}
              {!loadingUsers && companyUsers.length === 0 && (
                <p style={{fontSize:13,color:"#777078"}}>No team members found.</p>
              )}
              {!loadingUsers && companyUsers.length > 0 && (
                <div style={{display:"grid",gap:10,marginTop:10}}>
                  {companyUsers.map((u) => {
                    const isCurrentUser = u.id === user.id;
                    const isActive = u.is_active !== false;
                    const isBusy = userActionLoadingId === u.id;
                    return (
                      <div
                        key={u.id}
                        style={{
                          display:"flex",
                          justifyContent:"space-between",
                          alignItems:"center",
                          gap:12,
                          padding:"12px 14px",
                          borderRadius:8,
                          border:"1px solid #f0ebed",
                          background: isActive ? "#fff" : "#fdf8f8",
                        }}
                      >
                        <div>
                          <div style={{display:"flex",alignItems:"center",gap:8}}>
                            <strong style={{color:"#292326",fontSize:14}}>{u.name || u.email}</strong>
                            <span
                              className="invite-badge"
                              style={{
                                background: u.role === "admin" ? "#fbf0f4" : "#f4f1f2",
                                color: u.role === "admin" ? "#701F39" : "#514950",
                              }}
                            >
                              {u.role}
                            </span>
                            <span
                              className="invite-badge"
                              style={{
                                background: isActive ? "#eef8f1" : "#fff2f1",
                                color: isActive ? "#27643b" : "#9b2c26",
                              }}
                            >
                              {isActive ? "Active" : "Deactivated"}
                            </span>
                          </div>
                          <div style={{fontSize:12,color:"#777078",marginTop:3}}>
                            {u.email}
                            {u.email_verified ? " · Verified" : " · Unverified"}
                            {isCurrentUser ? " · (Current Admin - You)" : ""}
                          </div>
                        </div>

                        <div style={{display:"flex",alignItems:"center",gap:8}}>
                          {!isCurrentUser && (
                            <>
                              {isActive ? (
                                <button
                                  type="button"
                                  className="settings-secondary"
                                  style={{padding:"6px 10px",fontSize:12,color:"#9b2c26",borderColor:"#f0cfcc"}}
                                  disabled={isBusy}
                                  onClick={() => deactivateUser(u.id)}
                                >
                                  {isBusy ? "Updating..." : "Deactivate"}
                                </button>
                              ) : (
                                <button
                                  type="button"
                                  className="settings-secondary"
                                  style={{padding:"6px 10px",fontSize:12,color:"#27643b",borderColor:"#cfe6d5"}}
                                  disabled={isBusy}
                                  onClick={() => activateUser(u.id)}
                                >
                                  {isBusy ? "Updating..." : "Activate"}
                                </button>
                              )}
                              <button
                                type="button"
                                className="settings-secondary"
                                style={{padding:"6px 10px",fontSize:12}}
                                disabled={isBusy}
                                onClick={() => revokeSessions(u.id)}
                              >
                                Revoke Sessions
                              </button>
                            </>
                          )}
                          {isCurrentUser && (
                            <span style={{fontSize:12,color:"#777078",fontStyle:"italic"}}>Active (Your Account)</span>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </article>
          </>
        )}
        </div>

        <div style={{display:"grid",gap:18}}>
          <article className="settings-card">
            <div className="settings-kicker">ACCOUNT DETAILS</div>
            <h2>Account details</h2>
            <div className="settings-info-list">
              <div className="settings-info-row"><span>Account holder</span><strong>{user.name || "—"}</strong></div>
              <div className="settings-info-row"><span>Email</span><strong>{user.email || "—"}</strong></div>
              <div className="settings-info-row"><span>Email status</span><strong style={{color:"#287343"}}>{user.email_verified === false ? "Unverified" : "Verified"}</strong></div>
              <div className="settings-info-row"><span>Access role</span><strong>{isPlatformAdmin ? "Platform Super Administrator" : (user.role || "—")}</strong></div>
              <div className="settings-info-row"><span>Authorization scope</span><strong>{isPlatformAdmin ? "Platform Owner (Global Scope)" : "Company Workspace Scope"}</strong></div>
              <div className="settings-info-row"><span>Account status</span><strong style={{color:"#287343"}}>Signed in</strong></div>
            </div>
          </article>

          <article className="settings-card">
            <div className="settings-kicker">{isPlatformAdmin ? "PLATFORM DETAILS" : "WORKSPACE DETAILS"}</div>
            <h2>{isPlatformAdmin ? "MEMORA Platform" : "MEMORA workspace"}</h2>
            <div className="settings-info-list">
              <div className="settings-info-row"><span>Workspace</span><strong>{isPlatformAdmin ? "Platform Administration" : (user.company?.name || "—")}</strong></div>
              <div className="settings-info-row"><span>Workspace ID</span><strong>{user.company?.id ?? "—"}</strong></div>
              <div className="settings-info-row"><span>Platform</span><strong>MEMORA Unified</strong></div>
            </div>
            <div className="settings-note">Security note: passwords and invitation tokens are never displayed in this workspace. To change your password, use the password reset flow from the login screen.</div>
          </article>
        </div>
      </div>
    </section>
  );
}

// ============================================================
// ENTERPRISE ANALYTICS (PHASE 8B)
// ============================================================

function formatLatency(ms) {
  if (typeof ms !== "number" || isNaN(ms) || ms < 0) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

function formatAnalyticsDate(isoStr) {
  if (!isoStr) return "—";
  try {
    const d = new Date(isoStr);
    return d.toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return String(isoStr);
  }
}

function QueryVolumeChart({ series = [] }) {
  const [hoveredPoint, setHoveredPoint] = useState(null);

  if (!series || !Array.isArray(series) || series.length === 0) {
    return (
      <div className="analytics-chart-empty">
        <p>No query volume recorded for this time range.</p>
      </div>
    );
  }

  const maxTotal = Math.max(1, ...(series || []).map((s) => s?.total_queries || 0));
  const yCeil = Math.ceil(maxTotal * 1.15) || 5;

  const width = 640;
  const height = 180;
  const padLeft = 40;
  const padRight = 20;
  const padTop = 20;
  const padBottom = 30;

  const chartW = width - padLeft - padRight;
  const chartH = height - padTop - padBottom;
  const slotW = chartW / series.length;
  const barW = Math.max(3, Math.min(20, slotW * 0.65));

  const labelInterval = series.length > 20 ? 5 : series.length > 10 ? 3 : 1;

  return (
    <div className="analytics-chart-container">
      <div className="analytics-chart-header">
        <div className="analytics-chart-legend">
          <span className="legend-indicator verified"></span>
          <span className="legend-text">Verified</span>
          <span className="legend-indicator unverified"></span>
          <span className="legend-text">Other / Unverified</span>
        </div>
        {hoveredPoint && (
          <div className="analytics-chart-hover-pill">
            <strong>{hoveredPoint.date}</strong>: {hoveredPoint.total_queries} queries (
            {hoveredPoint.verified_queries} verified, avg {formatLatency(hoveredPoint.avg_latency_ms || 0)})
          </div>
        )}
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="analytics-volume-svg"
        preserveAspectRatio="xMidYMid meet"
      >
        {[0, 0.5, 1].map((pct) => {
          const y = padTop + chartH * (1 - pct);
          const val = Math.round(yCeil * pct);
          return (
            <g key={pct} className="chart-gridline-group">
              <line
                x1={padLeft}
                y1={y}
                x2={padLeft + chartW}
                y2={y}
                stroke="#eee5e8"
                strokeDasharray={pct === 0 ? "none" : "3,3"}
              />
              <text
                x={padLeft - 6}
                y={y + 3}
                textAnchor="end"
                className="chart-axis-label"
              >
                {val}
              </text>
            </g>
          );
        })}

        {series.map((pt, idx) => {
          const total = pt.total_queries || 0;
          const verified = pt.verified_queries || 0;

          const totalBarH = total > 0 ? Math.max(3, (total / yCeil) * chartH) : 0;
          const verifiedH = total > 0 ? (verified / total) * totalBarH : 0;
          const unverifiedH = totalBarH - verifiedH;

          const cx = padLeft + idx * slotW + slotW / 2;
          const x = cx - barW / 2;
          const yBase = padTop + chartH;

          const isHovered = hoveredPoint?.date === pt.date;

          return (
            <g
              key={pt.date || idx}
              className={`chart-bar-group ${isHovered ? "hovered" : ""}`}
              onMouseEnter={() => setHoveredPoint(pt)}
              onMouseLeave={() => setHoveredPoint(null)}
              style={{ cursor: "pointer" }}
            >
              <rect
                x={cx - slotW / 2}
                y={padTop}
                width={slotW}
                height={chartH}
                fill="transparent"
              />

              {total > 0 && (
                <>
                  {unverifiedH > 0 && (
                    <rect
                      x={x}
                      y={yBase - totalBarH}
                      width={barW}
                      height={unverifiedH}
                      fill="#f59e0b"
                      rx={2}
                    />
                  )}
                  {verifiedH > 0 && (
                    <rect
                      x={x}
                      y={yBase - verifiedH}
                      width={barW}
                      height={verifiedH}
                      fill="#10b981"
                      rx={2}
                    />
                  )}
                </>
              )}

              {total === 0 && (
                <circle
                  cx={cx}
                  y={yBase - 2}
                  r={1.5}
                  fill="#d5b9c2"
                  opacity={0.6}
                />
              )}

              {idx % labelInterval === 0 && (
                <text
                  x={cx}
                  y={yBase + 16}
                  textAnchor="middle"
                  className="chart-axis-label"
                >
                  {pt.date ? pt.date.slice(5) : ""}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

class AnalyticsErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, errorInfo) {
    console.error("Analytics render error:", error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      return (
        <section className="analytics-shell">
          <div className="feedback-panel error-panel" style={{ margin: "24px 0", padding: "24px" }}>
            <h3>Analytics Dashboard Temporarily Unavailable</h3>
            <p>{this.state.error?.message || "An unexpected error occurred while rendering telemetry data."}</p>
            <button
              type="button"
              className="topbar-nav-btn"
              style={{ marginTop: "14px", background: "var(--wine)", color: "#fff", padding: "8px 16px" }}
              onClick={() => {
                this.setState({ hasError: false, error: null });
                if (this.props.onRetry) {
                  this.props.onRetry();
                }
              }}
            >
              Retry Loading Telemetry
            </button>
          </div>
        </section>
      );
    }
    return this.props.children;
  }
}

function AnalyticsDashboard({ user }) {
  const [timeRangeDays, setTimeRangeDays] = useState(30);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Core metrics state
  const [summary, setSummary] = useState(null);
  const [volumeSeries, setVolumeSeries] = useState([]);
  const [quality, setQuality] = useState(null);
  const [latency, setLatency] = useState(null);
  const [unanswered, setUnanswered] = useState(null);
  const [sources, setSources] = useState([]);

  // Query history state
  const [historyQueries, setHistoryQueries] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyPage, setHistoryPage] = useState(1);
  const [historyTotalCount, setHistoryTotalCount] = useState(0);
  const [historyTotalPages, setHistoryTotalPages] = useState(1);
  const [historyStatus, setHistoryStatus] = useState("all");
  const [historySearch, setHistorySearch] = useState("");
  const [searchInput, setSearchInput] = useState("");

  // Detail drill-down modal
  const [selectedQueryDetail, setSelectedQueryDetail] = useState(null);

  // Fetch telemetry cards and charts
  useEffect(() => {
    let active = true;

    Promise.all([
      apiRequest(`/company/analytics/summary?days=${timeRangeDays}`),
      apiRequest(`/company/analytics/volume?days=${timeRangeDays}`),
      apiRequest(`/company/analytics/quality?days=${timeRangeDays}`),
      apiRequest(`/company/analytics/latency?days=${timeRangeDays}`),
      apiRequest(`/company/analytics/unanswered?days=${timeRangeDays}&limit=10`),
      apiRequest(`/company/analytics/sources?days=${timeRangeDays}&limit=10`),
    ])
      .then(([sumData, volData, qualData, latData, unansData, srcData]) => {
        if (!active) return;
        setSummary(sumData);
        setVolumeSeries(volData.series || []);
        setQuality(qualData);
        setLatency(latData);
        setUnanswered(unansData);
        setSources(srcData.sources || []);
        setError(null);
      })
      .catch((err) => {
        if (!active) return;
        setError(err.message || "Failed to load company analytics.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [timeRangeDays]);

  // Fetch paginated query history
  useEffect(() => {
    let active = true;

    const params = new URLSearchParams({
      page: String(historyPage),
      page_size: "15",
      days: String(timeRangeDays),
    });
    if (historyStatus && historyStatus !== "all") {
      params.set("status", historyStatus);
    }
    if (historySearch && historySearch.trim()) {
      params.set("search", historySearch.trim());
    }

    apiRequest(`/company/analytics/history?${params.toString()}`)
      .then((data) => {
        if (!active) return;
        setHistoryQueries(data.queries || []);
        setHistoryTotalCount(data.pagination?.total ?? data.total ?? 0);
        setHistoryTotalPages(data.pagination?.total_pages ?? data.total_pages ?? 1);
      })
      .catch((err) => {
        if (!active) return;
        console.error("Query history error:", err);
      })
      .finally(() => {
        if (active) setHistoryLoading(false);
      });

    return () => {
      active = false;
    };
  }, [timeRangeDays, historyPage, historyStatus, historySearch]);

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    setHistoryLoading(true);
    setHistoryPage(1);
    setHistorySearch(searchInput);
  };

  const handleStatusChange = (status) => {
    setHistoryLoading(true);
    setHistoryPage(1);
    setHistoryStatus(status);
  };

  // Status badge styling helper
  const renderStatusBadge = (status) => {
    switch (status) {
      case "verified":
        return <span className="status-badge status-verified">Verified</span>;
      case "partially_verified":
        return <span className="status-badge status-partially-verified">Partially Verified</span>;
      case "unverified":
        return <span className="status-badge status-unverified">Unverified</span>;
      case "insufficient_evidence":
        return <span className="status-badge status-insufficient">Insufficient Evidence</span>;
      case "rate_limited":
        return <span className="status-badge status-ratelimited">Rate Limited</span>;
      default:
        return <span className="status-badge status-streaming">{status || "Unknown"}</span>;
    }
  };

  return (
    <section className="analytics-shell">
      {/* Top Header & Range Controls */}
      <div className="analytics-top-header">
        <div>
          <p className="eyebrow">
            {user?.company?.name ? `${user.company.name.toUpperCase()} • TELEMETRY` : "ENTERPRISE TELEMETRY"}
          </p>
          <h1>Enterprise Analytics</h1>
          <p className="page-description">
            Company-scoped telemetry on query volume, verification health, latency percentiles, and knowledge coverage.
          </p>
        </div>

        <div className="analytics-range-controls">
          <div className="analytics-range-buttons">
            {[7, 30, 90].map((days) => (
              <button
                type="button"
                key={days}
                className={`analytics-range-btn ${timeRangeDays === days ? "active" : ""}`}
                onClick={() => {
                  setTimeRangeDays(days);
                  setLoading(true);
                  setHistoryLoading(true);
                  setHistoryPage(1);
                }}
              >
                {days} Days
              </button>
            ))}
          </div>
        </div>
      </div>

      {error && (
        <div className="feedback-panel error-panel" style={{ marginBottom: "20px" }}>
          <h3>Analytics Error</h3>
          <p>{error}</p>
        </div>
      )}

      {loading && !summary && <div className="loading-bar" style={{ marginBottom: "24px" }} />}

      {/* KPI Cards Grid */}
      <div className="analytics-stats-grid">
        <article className="analytics-stat-card">
          <span className="analytics-stat-label">TOTAL QUESTIONS</span>
          <div className="analytics-stat-value">
            {summary ? (summary.total_queries ?? summary.kpis?.total_queries ?? 0) : "—"}
          </div>
          <span className="analytics-stat-sub">
            Over the past {timeRangeDays} days
          </span>
        </article>

        <article className="analytics-stat-card">
          <span className="analytics-stat-label">VERIFICATION RATE</span>
          <div className="analytics-stat-value">
            {(() => {
              if (!summary) return "—";
              const total = summary.total_queries ?? summary.kpis?.total_queries ?? 0;
              const rate = summary.verification_rate ?? summary.verification_rate_pct ?? summary.kpis?.verification_rate_pct;
              if (total <= 0 || rate == null) return "No data";
              return `${rate}%`;
            })()}
          </div>
          <span className="analytics-stat-sub">
            Verified or partially verified answers
          </span>
        </article>

        <article className="analytics-stat-card">
          <span className="analytics-stat-label">ACTIVE USERS</span>
          <div className="analytics-stat-value">
            {summary ? (summary.active_users ?? summary.kpis?.active_users ?? 0) : "—"}
          </div>
          <span className="analytics-stat-sub">
            Team members asking questions
          </span>
        </article>

        <article className="analytics-stat-card">
          <span className="analytics-stat-label">LATENCY (P95)</span>
          <div className="analytics-stat-value">
            {(() => {
              if (!summary) return "—";
              const total = summary.total_queries ?? summary.kpis?.total_queries ?? 0;
              const p95 = summary.p95_total_latency_ms ?? summary.p95_latency_ms ?? summary.kpis?.p95_latency_ms;
              if (total <= 0 || !p95 || p95 <= 0) return "No data";
              return formatLatency(p95);
            })()}
          </div>
          <span className="analytics-stat-sub">
            Average: {(() => {
              if (!summary) return "—";
              const total = summary.total_queries ?? summary.kpis?.total_queries ?? 0;
              const avg = summary.avg_total_latency_ms ?? summary.avg_latency_ms ?? summary.kpis?.avg_latency_ms;
              if (total <= 0 || !avg || avg <= 0) return "No data";
              return formatLatency(avg);
            })()}
          </span>
        </article>

        <article className="analytics-stat-card">
          <span className="analytics-stat-label">UNANSWERED QUESTIONS</span>
          <div className="analytics-stat-value">
            {summary ? (summary.unanswered_queries ?? summary.unanswered_count ?? summary.kpis?.unanswered_count ?? 0) : "—"}
          </div>
          <span className="analytics-stat-sub">
            Insufficient evidence or knowledge gaps
          </span>
        </article>

        <article className="analytics-stat-card">
          <span className="analytics-stat-label">KNOWLEDGE BASE</span>
          <div className="analytics-stat-value">
            {summary ? (summary.total_documents ?? summary.active_documents ?? summary.kpis?.active_documents ?? 0) : "—"}{" "}
            <span className="stat-unit">docs</span>
          </div>
          <span className="analytics-stat-sub">
            {summary ? (summary.total_chunks ?? summary.active_chunks ?? summary.kpis?.active_chunks ?? 0) : "—"} total indexed chunks
          </span>
        </article>
      </div>

      {/* Main Visualizations Grid */}
      <div className="analytics-grid-two">
        {/* Left: Query Volume Chart */}
        <article className="analytics-card">
          <div className="analytics-card-header">
            <div>
              <h3>Daily Query Volume</h3>
              <p className="card-subtitle">Number of questions asked per day over time</p>
            </div>
          </div>
          <QueryVolumeChart series={volumeSeries} />
        </article>

        {/* Right: Answer Quality Breakdown */}
        <article className="analytics-card">
          <div className="analytics-card-header">
            <div>
              <h3>Answer Quality Distribution</h3>
              <p className="card-subtitle">Verification outcomes and grounding status</p>
            </div>
          </div>

          <div className="analytics-quality-content">
            {quality && quality.total_queries > 0 ? (
              <>
                {/* Horizontal Stacked Bar */}
                <div className="analytics-stacked-bar">
                  {(quality?.answer_quality?.verified?.count || 0) > 0 && (
                    <div
                      className="stacked-bar-segment segment-verified"
                      style={{ width: `${quality?.answer_quality?.verified?.percentage || 0}%` }}
                      title={`Verified: ${quality?.answer_quality?.verified?.count || 0} (${quality?.answer_quality?.verified?.percentage || 0}%)`}
                    />
                  )}
                  {(quality?.answer_quality?.partially_verified?.count || 0) > 0 && (
                    <div
                      className="stacked-bar-segment segment-partial"
                      style={{ width: `${quality?.answer_quality?.partially_verified?.percentage || 0}%` }}
                      title={`Partially Verified: ${quality?.answer_quality?.partially_verified?.count || 0} (${quality?.answer_quality?.partially_verified?.percentage || 0}%)`}
                    />
                  )}
                  {(quality?.answer_quality?.insufficient_evidence?.count || 0) > 0 && (
                    <div
                      className="stacked-bar-segment segment-insufficient"
                      style={{ width: `${quality?.answer_quality?.insufficient_evidence?.percentage || 0}%` }}
                      title={`Insufficient Evidence: ${quality?.answer_quality?.insufficient_evidence?.count || 0} (${quality?.answer_quality?.insufficient_evidence?.percentage || 0}%)`}
                    />
                  )}
                  {(quality?.answer_quality?.unverified?.count || 0) > 0 && (
                    <div
                      className="stacked-bar-segment segment-unverified"
                      style={{ width: `${quality?.answer_quality?.unverified?.percentage || 0}%` }}
                      title={`Unverified: ${quality?.answer_quality?.unverified?.count || 0} (${quality?.answer_quality?.unverified?.percentage || 0}%)`}
                    />
                  )}
                  {(quality?.answer_quality?.rate_limited?.count || 0) > 0 && (
                    <div
                      className="stacked-bar-segment segment-ratelimited"
                      style={{ width: `${quality?.answer_quality?.rate_limited?.percentage || 0}%` }}
                      title={`Rate Limited: ${quality?.answer_quality?.rate_limited?.count || 0} (${quality?.answer_quality?.rate_limited?.percentage || 0}%)`}
                    />
                  )}
                </div>

                {/* Quality Legend List */}
                <div className="analytics-quality-list">
                  <div className="quality-item">
                    <span className="dot dot-verified" />
                    <span className="quality-name">Verified</span>
                    <strong className="quality-count">{quality?.answer_quality?.verified?.count ?? 0}</strong>
                    <span className="quality-pct">({quality?.answer_quality?.verified?.percentage ?? 0}%)</span>
                  </div>

                  <div className="quality-item">
                    <span className="dot dot-partial" />
                    <span className="quality-name">Partially Verified</span>
                    <strong className="quality-count">{quality?.answer_quality?.partially_verified?.count ?? 0}</strong>
                    <span className="quality-pct">({quality?.answer_quality?.partially_verified?.percentage ?? 0}%)</span>
                  </div>

                  <div className="quality-item">
                    <span className="dot dot-insufficient" />
                    <span className="quality-name">Insufficient Evidence</span>
                    <strong className="quality-count">{quality?.answer_quality?.insufficient_evidence?.count ?? 0}</strong>
                    <span className="quality-pct">({quality?.answer_quality?.insufficient_evidence?.percentage ?? 0}%)</span>
                  </div>

                  <div className="quality-item">
                    <span className="dot dot-unverified" />
                    <span className="quality-name">Unverified</span>
                    <strong className="quality-count">{quality?.answer_quality?.unverified?.count ?? 0}</strong>
                    <span className="quality-pct">({quality?.answer_quality?.unverified?.percentage ?? 0}%)</span>
                  </div>

                  <div className="quality-item">
                    <span className="dot dot-ratelimited" />
                    <span className="quality-name">Rate Limited</span>
                    <strong className="quality-count">{quality?.answer_quality?.rate_limited?.count ?? 0}</strong>
                    <span className="quality-pct">({quality?.answer_quality?.rate_limited?.percentage ?? 0}%)</span>
                  </div>
                </div>

                <div className="analytics-answerability-row">
                  <div className="analytics-answerability-title">
                    <span>Grounding Answerability:</span>
                  </div>
                  <div className="analytics-answerability-breakdown">
                    <span className="ans-badge ans-badge-answerable" title="Directly answerable queries">
                      <strong>{quality?.answerability?.answerable?.count ?? 0}</strong> answerable ({quality?.answerability?.answerable?.percentage ?? 0}%)
                    </span>
                    <span className="ans-sep">•</span>
                    <span className="ans-badge ans-badge-partial" title="Partially answerable queries">
                      <strong>{quality?.answerability?.partially_answerable?.count ?? 0}</strong> partially answerable ({quality?.answerability?.partially_answerable?.percentage ?? 0}%)
                    </span>
                    <span className="ans-sep">•</span>
                    <span className="ans-badge ans-badge-unanswerable" title="Unanswerable or abstained queries">
                      <strong>{quality?.answerability?.unanswerable?.count ?? 0}</strong> unanswerable ({quality?.answerability?.unanswerable?.percentage ?? 0}%)
                    </span>
                    {(quality?.answerability?.unclassified?.count ?? 0) > 0 && (
                      <>
                        <span className="ans-sep">•</span>
                        <span className="ans-badge ans-badge-unclassified" title="Unclassified or legacy queries">
                          <strong>{quality.answerability.unclassified.count}</strong> unclassified ({quality.answerability.unclassified.percentage}%)
                        </span>
                      </>
                    )}
                  </div>
                </div>
              </>
            ) : (
              <div className="analytics-chart-empty">
                <p>No queries evaluated yet in this period.</p>
              </div>
            )}
          </div>
        </article>
      </div>

      {/* Latency & Knowledge Gaps Grid */}
      <div className="analytics-grid-two" style={{ marginTop: "24px" }}>
        {/* Left: Latency Percentiles */}
        <article className="analytics-card">
          <div className="analytics-card-header">
            <div>
              <h3>Response Latency Percentiles</h3>
              <p className="card-subtitle">End-to-end and retrieval execution speeds</p>
            </div>
          </div>

          <div className="analytics-latency-grid">
            <div className="latency-metric-box">
              <span className="latency-metric-label">AVERAGE</span>
              <strong className="latency-metric-val">
                {latency && (latency.total_latency?.count || 0) > 0 && latency.total_latency?.avg > 0
                  ? formatLatency(latency.total_latency.avg)
                  : "No data"}
              </strong>
            </div>
            <div className="latency-metric-box">
              <span className="latency-metric-label">MEDIAN (P50)</span>
              <strong className="latency-metric-val">
                {latency && (latency.total_latency?.count || 0) > 0 && latency.total_latency?.median > 0
                  ? formatLatency(latency.total_latency.median)
                  : "No data"}
              </strong>
            </div>
            <div className="latency-metric-box">
              <span className="latency-metric-label">90TH PERCENTILE</span>
              <strong className="latency-metric-val">
                {latency && (latency.total_latency?.count || 0) > 0 && latency.total_latency?.p90 > 0
                  ? formatLatency(latency.total_latency.p90)
                  : "No data"}
              </strong>
            </div>
            <div className="latency-metric-box">
              <span className="latency-metric-label">95TH PERCENTILE</span>
              <strong className="latency-metric-val">
                {latency && (latency.total_latency?.count || 0) > 0 && latency.total_latency?.p95 > 0
                  ? formatLatency(latency.total_latency.p95)
                  : "No data"}
              </strong>
            </div>
          </div>

          {latency && (
            <div className="latency-stages-breakdown">
              <div className="stage-row">
                <span className="stage-name">Retrieval Pipeline (P95)</span>
                <div className="stage-bar-track">
                  <div
                    className="stage-bar-fill retrieval"
                    style={{
                      width: `${Math.min(
                        100,
                        (((latency.retrieval_latency?.p95 || 0) > 0 ? latency.retrieval_latency.p95 : 0) /
                          Math.max(1, latency.total_latency?.p95 || 1)) *
                          100
                      )}%`,
                    }}
                  />
                </div>
                <span className="stage-val">
                  {(latency.retrieval_latency?.count || 0) > 0 && (latency.retrieval_latency?.p95 || 0) > 0
                    ? formatLatency(latency.retrieval_latency.p95)
                    : "No data"}
                </span>
              </div>

              <div className="stage-row">
                <span className="stage-name">Verification Engine (P95)</span>
                <div className="stage-bar-track">
                  <div
                    className="stage-bar-fill verification"
                    style={{
                      width: `${Math.min(
                        100,
                        (((latency.verification_latency?.p95 || 0) > 0 ? latency.verification_latency.p95 : 0) /
                          Math.max(1, latency.total_latency?.p95 || 1)) *
                          100
                      )}%`,
                    }}
                  />
                </div>
                <span className="stage-val">
                  {(latency.verification_latency?.count || 0) > 0 && (latency.verification_latency?.p95 || 0) > 0
                    ? formatLatency(latency.verification_latency.p95)
                    : "No data"}
                </span>
              </div>
            </div>
          )}
        </article>

        {/* Right: Unanswered Questions & Missing Topics */}
        <article className="analytics-card">
          <div className="analytics-card-header">
            <div>
              <h3>Knowledge Gaps & Unanswered Questions</h3>
              <p className="card-subtitle">Identified gaps where documentation is missing or insufficient</p>
            </div>
          </div>

          <div className="analytics-unanswered-content">
            {((unanswered?.common_missing_topics?.length || 0) > 0 || (unanswered?.top_missing_topics?.length || 0) > 0) && (
              <div className="missing-topics-wrap">
                <span className="missing-topics-label">Frequently Missing Topics:</span>
                <div className="missing-topic-tags">
                  {(unanswered.common_missing_topics || unanswered.top_missing_topics || []).map((item, idx) => (
                    <span key={idx} className="missing-topic-tag">
                      {item.topic} <span className="topic-badge">{item.count}</span>
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div className="unanswered-list">
              {((unanswered?.unanswered_questions?.length || 0) > 0 || (unanswered?.common_unanswered_queries?.length || 0) > 0) ? (
                (unanswered.unanswered_questions || unanswered.common_unanswered_queries || []).map((q, idx) => (
                  <div key={idx} className="unanswered-row">
                    <div className="unanswered-text">"{q.query_text}"</div>
                    <div className="unanswered-meta">
                      <span className="unanswered-count">Asked {q.count} time{q.count > 1 ? "s" : ""}</span>
                      <span className="unanswered-date">{formatAnalyticsDate(q.last_asked)}</span>
                    </div>
                  </div>
                ))
              ) : (
                <div className="analytics-chart-empty">
                  <p>No unanswered queries recorded in this time range.</p>
                </div>
              )}
            </div>
          </div>
        </article>
      </div>

      {/* Top Knowledge Sources */}
      <article className="analytics-card" style={{ marginTop: "24px" }}>
        <div className="analytics-card-header">
          <div>
            <h3>Most Frequently Accessed Knowledge Sources</h3>
            <p className="card-subtitle">Documents most referenced by RAG synthesis and groundings</p>
          </div>
        </div>

        {sources && sources.length > 0 ? (
          <div className="analytics-sources-list">
            {sources.map((src, idx) => (
              <div key={idx} className="source-rank-row">
                <div className="source-rank-number">#{idx + 1}</div>
                <div className="source-rank-info">
                  <strong>{src.doc_title || src.document_title || "Unknown Document"}</strong>
                  <span>{src.distinct_chunks} distinct chunk{src.distinct_chunks !== 1 ? "s" : ""} referenced</span>
                </div>
                <div className="source-rank-stat">
                  <strong>{src.citation_count}</strong>
                  <span>citations</span>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="analytics-chart-empty">
            <p>No knowledge source citations recorded in this time range.</p>
          </div>
        )}
      </article>

      {/* Query History Log */}
      <article className="analytics-card" style={{ marginTop: "24px" }}>
        <div className="analytics-card-header">
          <div>
            <h3>Audit Query History</h3>
            <p className="card-subtitle">Full searchable log of enterprise questions and verification results</p>
          </div>
        </div>

        {/* Filter & Search Bar */}
        <div className="analytics-history-controls">
          <form className="analytics-search-form" onSubmit={handleSearchSubmit}>
            <input
              type="text"
              placeholder="Search queries, users, or query IDs..."
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              className="analytics-search-input"
            />
            <button type="submit" className="analytics-search-btn">
              Search
            </button>
          </form>

          <div className="analytics-status-tabs">
            {[
              ["all", "All"],
              ["verified", "Verified"],
              ["partially_verified", "Partially Verified"],
              ["insufficient_evidence", "Insufficient"],
              ["unverified", "Unverified"],
            ].map(([val, label]) => (
              <button
                type="button"
                key={val}
                className={`analytics-tab-btn ${historyStatus === val ? "active" : ""}`}
                onClick={() => handleStatusChange(val)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {/* Table */}
        <div className="analytics-table-wrap">
          {historyLoading ? (
            <div className="loading-bar" style={{ margin: "20px 0" }} />
          ) : historyQueries.length > 0 ? (
            <table className="analytics-table">
              <thead>
                <tr>
                  <th>Timestamp</th>
                  <th>Question</th>
                  <th>Status</th>
                  <th>Latency</th>
                  <th>Sources</th>
                  <th>User</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {historyQueries.map((item) => (
                  <tr key={item.query_id || item.id}>
                    <td className="cell-date">{formatAnalyticsDate(item.created_at)}</td>
                    <td className="cell-query" title={item.query_text}>
                      {item.query_text}
                    </td>
                    <td>{renderStatusBadge(item.answer_status)}</td>
                    <td className="cell-latency">{formatLatency(item.total_latency_ms)}</td>
                    <td>{item.num_sources || 0}</td>
                    <td className="cell-user">{item.user_name || "—"}</td>
                    <td>
                      <button
                        type="button"
                        className="analytics-detail-btn"
                        onClick={() => setSelectedQueryDetail(item)}
                      >
                        Details
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <div className="analytics-chart-empty">
              <p>No queries matched the selected filters.</p>
            </div>
          )}
        </div>

        {/* Pagination */}
        {historyTotalPages > 1 && (
          <div className="analytics-pagination">
            <button
              type="button"
              disabled={historyPage <= 1}
              onClick={() => {
                setHistoryLoading(true);
                setHistoryPage((p) => Math.max(1, p - 1));
              }}
              className="analytics-page-btn"
            >
              Previous
            </button>
            <span className="analytics-page-info">
              Page {historyPage} of {historyTotalPages} ({historyTotalCount} total)
            </span>
            <button
              type="button"
              disabled={historyPage >= historyTotalPages}
              onClick={() => {
                setHistoryLoading(true);
                setHistoryPage((p) => Math.min(historyTotalPages, p + 1));
              }}
              className="analytics-page-btn"
            >
              Next
            </button>
          </div>
        )}
      </article>

      {/* Query Detail Modal */}
      {selectedQueryDetail && (
        <div className="modal-backdrop" onClick={() => setSelectedQueryDetail(null)}>
          <div
            className="modal-card"
            style={{ maxWidth: "680px" }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="modal-header">
              <h2>Query Telemetry Audit</h2>
              <button
                type="button"
                className="modal-close-btn"
                onClick={() => setSelectedQueryDetail(null)}
              >
                ✕
              </button>
            </div>

            <div className="analytics-modal-body">
              <div className="audit-field">
                <span className="audit-label">QUESTION</span>
                <p className="audit-query-text">{selectedQueryDetail.query_text}</p>
              </div>

              <div className="audit-stats-grid">
                <div className="audit-stat-item">
                  <span className="audit-label">STATUS</span>
                  <div>{renderStatusBadge(selectedQueryDetail.answer_status)}</div>
                </div>

                <div className="audit-stat-item">
                  <span className="audit-label">ANSWERABILITY</span>
                  <strong>
                    {selectedQueryDetail.answerability === "ANSWERABLE"
                      ? "Directly Answerable"
                      : selectedQueryDetail.answerability === "PARTIALLY_ANSWERABLE"
                      ? "Partially Answerable"
                      : selectedQueryDetail.answerability === "NOT_ANSWERABLE"
                      ? "Not Answerable"
                      : selectedQueryDetail.answerability || "Answerable"}
                  </strong>
                </div>

                <div className="audit-stat-item">
                  <span className="audit-label">CONFIDENCE</span>
                  <strong>{selectedQueryDetail.verification_confidence || "LOW"}</strong>
                </div>

                <div className="audit-stat-item">
                  <span className="audit-label">TOTAL LATENCY</span>
                  <strong>{formatLatency(selectedQueryDetail.total_latency_ms)}</strong>
                </div>

                <div className="audit-stat-item">
                  <span className="audit-label">RETRIEVAL LATENCY</span>
                  <strong>{formatLatency(selectedQueryDetail.retrieval_latency_ms)}</strong>
                </div>

                <div className="audit-stat-item">
                  <span className="audit-label">VERIFICATION LATENCY</span>
                  <strong>{formatLatency(selectedQueryDetail.verification_latency_ms)}</strong>
                </div>

                <div className="audit-stat-item">
                  <span className="audit-label">USER</span>
                  <span>{selectedQueryDetail.user_name || "—"}</span>
                </div>

                <div className="audit-stat-item">
                  <span className="audit-label">TIMESTAMP</span>
                  <span>{formatAnalyticsDate(selectedQueryDetail.created_at)}</span>
                </div>
              </div>

              {selectedQueryDetail.sources?.length > 0 && (
                <div className="audit-field" style={{ marginTop: "16px" }}>
                  <span className="audit-label">
                    CITED SOURCES ({selectedQueryDetail.sources.length})
                  </span>
                  <div className="audit-sources-list">
                    {selectedQueryDetail.sources.map((s, idx) => (
                      <div key={idx} className="audit-source-pill">
                        <strong>{s.title || s.doc_title || "Document"}</strong>
                        {s.chunk_id && <span>(Chunk {s.chunk_id})</span>}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {selectedQueryDetail.missing_aspects?.length > 0 && (
                <div className="audit-field" style={{ marginTop: "16px" }}>
                  <span className="audit-label">MISSING ASPECTS</span>
                  <div className="audit-missing-list">
                    {selectedQueryDetail.missing_aspects.map((aspect, idx) => (
                      <span key={idx} className="missing-topic-tag">
                        {aspect}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <div className="modal-actions" style={{ marginTop: "20px" }}>
              <button
                type="button"
                className="secondary-btn"
                onClick={() => setSelectedQueryDetail(null)}
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

// ============================================================
// KNOWLEDGE BASE (PHASE 8A)
// ============================================================

function formatFileSize(bytes) {
  if (typeof bytes !== "number" || isNaN(bytes) || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatDocDate(isoStr) {
  if (!isoStr) return "—";
  try {
    const d = new Date(isoStr);
    return isNaN(d.getTime())
      ? isoStr
      : d.toLocaleDateString(undefined, {
          month: "short",
          day: "numeric",
          year: "numeric",
          hour: "2-digit",
          minute: "2-digit",
        });
  } catch {
    return isoStr;
  }
}

function KnowledgeBase({ user }) {
  const [documents, setDocuments] = useState([]);
  const [loadingDocs, setLoadingDocs] = useState(true);
  const [listError, setListError] = useState("");
  const [listSuccess, setListSuccess] = useState("");

  // Upload form state
  const [uploadFile, setUploadFile] = useState(null);
  const [uploadTitle, setUploadTitle] = useState("");
  const [isReplacing, setIsReplacing] = useState(false);
  const [replacesDocId, setReplacesDocId] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadStage, setUploadStage] = useState("");
  const [uploadError, setUploadError] = useState("");
  const [uploadSuccess, setUploadSuccess] = useState("");
  const [isDragOver, setIsDragOver] = useState(false);

  // Search and filter state
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");

  // Modals state
  const [selectedDoc, setSelectedDoc] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const fileInputRef = useRef(null);

  const fetchDocuments = async () => {
    try {
      setLoadingDocs(true);
      const data = await apiRequest("/company/documents");
      setDocuments(data.documents || []);
    } catch (err) {
      setListError(err.message || "Failed to load company documents.");
    } finally {
      setLoadingDocs(false);
    }
  };

  useEffect(() => {
    let active = true;
    apiRequest("/company/documents")
      .then((data) => {
        if (active) setDocuments(data.documents || []);
      })
      .catch((err) => {
        if (active) setListError(err.message || "Failed to load company documents.");
      })
      .finally(() => {
        if (active) setLoadingDocs(false);
      });
    return () => {
      active = false;
    };
  }, []);

  function handleFileSelect(file) {
    setUploadError("");
    setUploadSuccess("");
    if (!file) return;

    if (file.size > 25 * 1024 * 1024) {
      setUploadError("File exceeds the maximum allowed size of 25 MB.");
      return;
    }
    const ext = "." + (file.name.split(".").pop() || "").toLowerCase();
    const allowed = [".pdf", ".docx", ".txt", ".md"];
    if (!allowed.includes(ext)) {
      setUploadError("Unsupported format. Please select a PDF, DOCX, TXT, or MD file.");
      return;
    }

    setUploadFile(file);
    if (!uploadTitle.trim()) {
      const cleanName = file.name.replace(/\.[^/.]+$/, "");
      setUploadTitle(cleanName);
    }
  }

  function handleDrop(e) {
    e.preventDefault();
    setIsDragOver(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      handleFileSelect(e.dataTransfer.files[0]);
    }
  }

  async function handleUpload(e) {
    e.preventDefault();
    if (!uploadFile) {
      setUploadError("Please select a file to upload.");
      return;
    }
    if (uploadFile.size > 25 * 1024 * 1024) {
      setUploadError("File size exceeds 25 MB limit.");
      return;
    }

    setUploading(true);
    setUploadError("");
    setUploadSuccess("");
    setUploadStage("Uploading file and processing text...");

    try {
      const formData = new FormData();
      formData.append("file", uploadFile);
      if (uploadTitle.trim()) {
        formData.append("title", uploadTitle.trim());
      }
      if (isReplacing && replacesDocId) {
        formData.append("replaces_doc_id", replacesDocId);
      }

      const data = await apiRequest("/company/documents/upload", {
        method: "POST",
        body: formData,
      });

      const vText = data.document?.version ? ` (v${data.document.version})` : "";
      setUploadSuccess(
        `Document "${data.document?.title || uploadFile.name}"${vText} uploaded successfully! Indexed ${data.chunks_indexed || 0} chunks.`
      );
      setUploadFile(null);
      setUploadTitle("");
      setIsReplacing(false);
      setReplacesDocId("");
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
      await fetchDocuments();
    } catch (err) {
      if (err.status === 409) {
        setUploadError(
          "Duplicate Document: A document with identical content (SHA-256) is already indexed in your company knowledge base."
        );
      } else {
        setUploadError(err.message || "Failed to upload document.");
      }
    } finally {
      setUploading(false);
      setUploadStage("");
    }
  }

  async function handleDownload(doc) {
    try {
      const baseUrl = getApiBaseUrl();
      const res = await fetch(`${baseUrl}/company/documents/${doc.doc_id}/download`, {
        credentials: "include",
      });
      if (!res.ok) {
        throw new Error(`Download failed (${res.status})`);
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = doc.filename || "document";
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setListError(err.message || "Failed to download document.");
    }
  }

  async function handleDeleteConfirm() {
    if (!deleteTarget) return;
    setDeleting(true);
    setListError("");
    setListSuccess("");
    try {
      await apiRequest(`/company/documents/${deleteTarget.doc_id}`, {
        method: "DELETE",
      });
      setListSuccess(`Document "${deleteTarget.title}" was deactivated and removed from active retrieval.`);
      setDeleteTarget(null);
      await fetchDocuments();
    } catch (err) {
      setListError(err.message || "Failed to delete document.");
    } finally {
      setDeleting(false);
    }
  }

  const activeDocs = useMemo(() => {
    return documents.filter((d) => d.status !== "deleted");
  }, [documents]);

  const filteredDocs = useMemo(() => {
    return documents.filter((doc) => {
      if (statusFilter !== "all" && doc.status !== statusFilter) {
        return false;
      }
      if (searchQuery.trim()) {
        const q = searchQuery.trim().toLowerCase();
        const titleMatch = (doc.title || "").toLowerCase().includes(q);
        const fileMatch = (doc.filename || "").toLowerCase().includes(q);
        const idMatch = (doc.doc_id || "").toLowerCase().includes(q);
        if (!titleMatch && !fileMatch && !idMatch) {
          return false;
        }
      }
      return true;
    });
  }, [documents, statusFilter, searchQuery]);

  const stats = useMemo(() => {
    const totalDocs = documents.length;
    const active = documents.filter((d) => d.status === "indexed").length;
    const totalChunks = documents
      .filter((d) => d.status === "indexed")
      .reduce((sum, d) => sum + (d.chunk_count || 0), 0);
    const totalBytes = documents.reduce((sum, d) => sum + (d.file_size_bytes || 0), 0);
    return { totalDocs, active, totalChunks, totalBytes };
  }, [documents]);

  return (
    <section className="kb-shell">
      <div className="page-heading">
        <p className="eyebrow">ENTERPRISE KNOWLEDGE MANAGEMENT</p>
        <h1>Knowledge Base</h1>
        <p className="page-description">
          Upload, version, and manage enterprise documents for {user.company?.name || "your company"}. Ingested documents are automatically chunked, embedded, and mapped into the organizational Knowledge Graph with strict tenant isolation.
        </p>
      </div>

      {/* KPI METRICS */}
      <div className="kb-stats-grid">
        <div className="kb-stat-card">
          <span className="kb-stat-label">TOTAL DOCUMENTS</span>
          <strong className="kb-stat-value">{stats.totalDocs}</strong>
          <span className="kb-stat-sub">Across all versions</span>
        </div>
        <div className="kb-stat-card">
          <span className="kb-stat-label">INDEXED & ACTIVE</span>
          <strong className="kb-stat-value">{stats.active}</strong>
          <span className="kb-stat-sub">Available in RAG retrieval</span>
        </div>
        <div className="kb-stat-card">
          <span className="kb-stat-label">EMBEDDED CHUNKS</span>
          <strong className="kb-stat-value">{stats.totalChunks}</strong>
          <span className="kb-stat-sub">FAISS & BM25 vector partitions</span>
        </div>
        <div className="kb-stat-card">
          <span className="kb-stat-label">STORAGE CONSUMPTION</span>
          <strong className="kb-stat-value">{formatFileSize(stats.totalBytes)}</strong>
          <span className="kb-stat-sub">Validated source artifacts</span>
        </div>
      </div>

      {/* UPLOAD SECTION */}
      <div className="kb-upload-card">
        <div className="kb-card-header">
          <div>
            <span className="settings-kicker">INGESTION PIPELINE</span>
            <h2>Upload & Index New Document</h2>
            <p>Supported file formats: PDF (.pdf), Microsoft Word (.docx), Plain Text (.txt), and Markdown (.md). Maximum file size: 25 MB.</p>
          </div>
        </div>

        {uploadError && <div className="settings-message settings-error">{uploadError}</div>}
        {uploadSuccess && <div className="settings-message settings-success">{uploadSuccess}</div>}

        <form onSubmit={handleUpload} className="kb-upload-form">
          <div
            className={`kb-dropzone ${isDragOver ? "drag-over" : ""} ${uploadFile ? "has-file" : ""}`}
            onDragOver={(e) => { e.preventDefault(); setIsDragOver(true); }}
            onDragLeave={(e) => { e.preventDefault(); setIsDragOver(false); }}
            onDrop={handleDrop}
            onClick={() => fileInputRef.current?.click()}
          >
            <input
              ref={fileInputRef}
              type="file"
              style={{ display: "none" }}
              accept=".pdf,.docx,.txt,.md"
              onChange={(e) => {
                if (e.target.files && e.target.files[0]) {
                  handleFileSelect(e.target.files[0]);
                }
              }}
            />
            {uploadFile ? (
              <div className="kb-file-summary">
                <span className="kb-file-icon">📄</span>
                <div className="kb-file-info">
                  <strong>{uploadFile.name}</strong>
                  <span>{formatFileSize(uploadFile.size)} · Click or drop to replace</span>
                </div>
              </div>
            ) : (
              <div className="kb-dropzone-prompt">
                <span className="kb-drop-icon">☁️</span>
                <strong>Choose a document or drag it here</strong>
                <span>PDF, DOCX, TXT, MD up to 25 MB</span>
              </div>
            )}
          </div>

          <div className="kb-upload-fields">
            <label>
              <span>Document Title (optional)</span>
              <input
                type="text"
                placeholder="e.g. Redwood Infrastructure Policy"
                value={uploadTitle}
                onChange={(e) => setUploadTitle(e.target.value)}
                disabled={uploading}
              />
            </label>

            {activeDocs.length > 0 && (
              <div className="kb-version-toggle">
                <label className="kb-checkbox-label">
                  <input
                    type="checkbox"
                    checked={isReplacing}
                    onChange={(e) => {
                      setIsReplacing(e.target.checked);
                      if (!e.target.checked) setReplacesDocId("");
                    }}
                    disabled={uploading}
                  />
                  <span>Upload as new version of an existing document</span>
                </label>

                {isReplacing && (
                  <select
                    value={replacesDocId}
                    onChange={(e) => setReplacesDocId(e.target.value)}
                    disabled={uploading}
                    className="kb-replaces-select"
                  >
                    <option value="">-- Select document to update (bumps version) --</option>
                    {activeDocs.map((d) => (
                      <option key={d.doc_id} value={d.doc_id}>
                        {d.title} (current: v{d.version}, {d.filename})
                      </option>
                    ))}
                  </select>
                )}
              </div>
            )}

            <div className="kb-upload-actions">
              <button
                type="submit"
                className="button button-primary"
                disabled={uploading || !uploadFile}
              >
                {uploading ? (
                  <span>⏳ {uploadStage || "Processing..."}</span>
                ) : (
                  <span>Ingest & Index Document →</span>
                )}
              </button>
            </div>
          </div>
        </form>
      </div>

      {/* DOCUMENT MANAGEMENT & LIST */}
      <div className="kb-list-card">
        <div className="kb-list-topbar">
          <div>
            <span className="settings-kicker">KNOWLEDGE REPOSITORY</span>
            <h2>Company Documents</h2>
          </div>

          <div className="kb-filter-controls">
            <input
              type="text"
              placeholder="Search documents by title or filename..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="kb-search-input"
            />

            <div className="kb-status-tabs">
              {["all", "indexed", "processing", "deleted"].map((st) => (
                <button
                  key={st}
                  type="button"
                  className={`kb-tab-btn ${statusFilter === st ? "active" : ""}`}
                  onClick={() => setStatusFilter(st)}
                >
                  {st.charAt(0).toUpperCase() + st.slice(1)}
                </button>
              ))}
            </div>

            <button
              type="button"
              className="button button-secondary button-small"
              onClick={fetchDocuments}
              disabled={loadingDocs}
              title="Refresh list"
            >
              🔄 Refresh
            </button>
          </div>
        </div>

        {listError && <div className="settings-message settings-error">{listError}</div>}
        {listSuccess && <div className="settings-message settings-success">{listSuccess}</div>}

        {loadingDocs ? (
          <div className="kb-loading">Loading company documents...</div>
        ) : filteredDocs.length === 0 ? (
          <div className="kb-empty">
            <span className="kb-empty-icon">📂</span>
            <h3>No documents found</h3>
            <p>
              {searchQuery || statusFilter !== "all"
                ? "No documents match your search or filter criteria."
                : "No documents have been uploaded to your company knowledge base yet. Use the upload tool above to get started."}
            </p>
          </div>
        ) : (
          <div className="kb-table-wrap">
            <table className="kb-table">
              <thead>
                <tr>
                  <th>DOCUMENT</th>
                  <th>VERSION</th>
                  <th>CHUNKS</th>
                  <th>SIZE</th>
                  <th>UPLOADED</th>
                  <th>STATUS</th>
                  <th>ACTIONS</th>
                </tr>
              </thead>
              <tbody>
                {filteredDocs.map((doc) => (
                  <tr key={doc.doc_id} className={doc.status === "deleted" ? "kb-row-deleted" : ""}>
                    <td>
                      <div className="kb-doc-info">
                        <strong>{doc.title}</strong>
                        <span className="kb-filename">{doc.filename}</span>
                      </div>
                    </td>
                    <td>
                      <div className="kb-version-badge-wrap">
                        <span className="kb-badge-version">v{doc.version}</span>
                        {doc.is_latest && <span className="kb-badge-latest">LATEST</span>}
                      </div>
                    </td>
                    <td>
                      <span className="kb-chunk-tag">{doc.chunk_count || 0} chunks</span>
                    </td>
                    <td>{formatFileSize(doc.file_size_bytes)}</td>
                    <td>{formatDocDate(doc.created_at)}</td>
                    <td>
                      <span className={`kb-status-badge ${doc.status || "indexed"}`}>
                        {doc.status || "indexed"}
                      </span>
                    </td>
                    <td>
                      <div className="kb-actions-cell">
                        <button
                          type="button"
                          className="kb-action-btn"
                          onClick={() => setSelectedDoc(doc)}
                          title="View metadata and chunks"
                        >
                          Details
                        </button>
                        <button
                          type="button"
                          className="kb-action-btn"
                          onClick={() => handleDownload(doc)}
                          title="Download original document"
                        >
                          Download
                        </button>
                        {doc.status !== "deleted" && (
                          <button
                            type="button"
                            className="kb-action-btn kb-action-delete"
                            onClick={() => setDeleteTarget(doc)}
                            title="Deactivate and delete document"
                          >
                            Delete
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* DOCUMENT DETAILS MODAL */}
      {selectedDoc && (
        <div className="kb-modal-backdrop" onClick={() => setSelectedDoc(null)}>
          <div className="kb-modal" onClick={(e) => e.stopPropagation()}>
            <div className="kb-modal-header">
              <h2>Document Details</h2>
              <button
                type="button"
                className="kb-modal-close"
                onClick={() => setSelectedDoc(null)}
              >
                ✕
              </button>
            </div>
            <div className="kb-modal-body">
              <div className="settings-info-list">
                <div className="settings-info-row">
                  <span>Document ID</span>
                  <strong>{selectedDoc.doc_id}</strong>
                </div>
                <div className="settings-info-row">
                  <span>Title</span>
                  <strong>{selectedDoc.title}</strong>
                </div>
                <div className="settings-info-row">
                  <span>Filename</span>
                  <strong>{selectedDoc.filename}</strong>
                </div>
                <div className="settings-info-row">
                  <span>Version</span>
                  <strong>
                    v{selectedDoc.version} {selectedDoc.is_latest ? "(Latest)" : "(Archived)"}
                  </strong>
                </div>
                <div className="settings-info-row">
                  <span>Status</span>
                  <strong className={`kb-status-text ${selectedDoc.status}`}>
                    {selectedDoc.status?.toUpperCase()}
                  </strong>
                </div>
                <div className="settings-info-row">
                  <span>SHA-256 Hash</span>
                  <strong className="kb-hash-text">{selectedDoc.sha256_hash}</strong>
                </div>
                <div className="settings-info-row">
                  <span>File Size</span>
                  <strong>{formatFileSize(selectedDoc.file_size_bytes)}</strong>
                </div>
                <div className="settings-info-row">
                  <span>MIME Type</span>
                  <strong>{selectedDoc.mime_type || "text/plain"}</strong>
                </div>
                <div className="settings-info-row">
                  <span>Indexed Chunks</span>
                  <strong>{selectedDoc.chunk_count || 0} chunks in vector/BM25 index</strong>
                </div>
                <div className="settings-info-row">
                  <span>Uploaded On</span>
                  <strong>{formatDocDate(selectedDoc.created_at)}</strong>
                </div>
              </div>
            </div>
            <div className="kb-modal-actions">
              <button
                type="button"
                className="button button-secondary button-small"
                onClick={() => handleDownload(selectedDoc)}
              >
                Download File
              </button>
              <button
                type="button"
                className="button button-primary button-small"
                onClick={() => setSelectedDoc(null)}
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* DELETE CONFIRMATION MODAL */}
      {deleteTarget && (
        <div className="kb-modal-backdrop" onClick={() => !deleting && setDeleteTarget(null)}>
          <div className="kb-modal" onClick={(e) => e.stopPropagation()}>
            <div className="kb-modal-header">
              <h2>Confirm Document Deletion</h2>
              <button
                type="button"
                className="kb-modal-close"
                onClick={() => !deleting && setDeleteTarget(null)}
                disabled={deleting}
              >
                ✕
              </button>
            </div>
            <div className="kb-modal-body">
              <p>
                Are you sure you want to deactivate and delete{" "}
                <strong>"{deleteTarget.title}"</strong> ({deleteTarget.filename}, v{deleteTarget.version})?
              </p>
              <div className="kb-delete-warning">
                ⚠️ <strong>Immediate Effect:</strong> This document's{" "}
                <strong>{deleteTarget.chunk_count || 0} indexed chunks</strong> will be deactivated from active FAISS and BM25 search immediately. All derived Knowledge Graph relationships will be removed. Full audit trail records remain preserved for compliance.
              </div>
            </div>
            <div className="kb-modal-actions">
              <button
                type="button"
                className="button button-secondary button-small"
                onClick={() => setDeleteTarget(null)}
                disabled={deleting}
              >
                Cancel
              </button>
              <button
                type="button"
                className="kb-delete-btn"
                onClick={handleDeleteConfirm}
                disabled={deleting}
              >
                {deleting ? "Deactivating..." : "Confirm Deactivation"}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

// ============================================================
// PLATFORM CONTROL CENTER (SUPER ADMIN DASHBOARD)
// ============================================================

function PlatformControlCenter({ user, onLogout }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const tab = searchParams.get("tab") || "overview";

  function switchTab(newTab) {
    setSearchParams({ tab: newTab });
  }

  // Data states
  const [stats, setStats] = useState(null);
  const [companies, setCompanies] = useState([]);
  const [users, setUsers] = useState([]);
  const [invitations, setInvitations] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

  // Action states
  const [newCompanyName, setNewCompanyName] = useState("");
  const [creatingCompany, setCreatingCompany] = useState(false);
  const [companyMessage, setCompanyMessage] = useState({ text: "", type: "" });

  const [selectedAdminCompany, setSelectedAdminCompany] = useState("");
  const [selectedAdminUser, setSelectedAdminUser] = useState("");
  const [designatingAdmin, setDesignatingAdmin] = useState(false);
  const [adminMessage, setAdminMessage] = useState({ text: "", type: "" });

  const [revokingUserId, setRevokingUserId] = useState(null);
  const [sessionMessage, setSessionMessage] = useState({ text: "", type: "" });

  const [approvingInviteId, setApprovingInviteId] = useState(null);
  const [inviteMessage, setInviteMessage] = useState({ text: "", type: "" });

  // Filters
  const [companySearch, setCompanySearch] = useState("");
  const [userSearch, setUserSearch] = useState("");
  const [userRoleFilter, setUserRoleFilter] = useState("all");
  const [inviteStatusFilter, setInviteStatusFilter] = useState("all");

  useEffect(() => {
    let active = true;

    Promise.allSettled([
      apiRequest("/platform/stats"),
      apiRequest("/platform/companies"),
      apiRequest("/platform/users"),
      apiRequest("/platform/invitations"),
    ])
      .then(([statsRes, compRes, usersRes, invRes]) => {
        if (!active) return;
        if (statsRes.status === "fulfilled") setStats(statsRes.value);
        if (compRes.status === "fulfilled") setCompanies(compRes.value.companies || []);
        if (usersRes.status === "fulfilled") setUsers(usersRes.value.users || []);
        if (invRes.status === "fulfilled") setInvitations(invRes.value.invitations || []);

        if (statsRes.status === "rejected" && compRes.status === "rejected") {
          setError("Failed to load platform data. Please verify your platform authorization.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [refreshKey]);

  async function handleCreateCompany(e) {
    e.preventDefault();
    const cleanName = newCompanyName.trim();
    if (!cleanName) return;
    setCreatingCompany(true);
    setCompanyMessage({ text: "", type: "" });
    try {
      const res = await apiRequest("/platform/companies", {
        method: "POST",
        body: JSON.stringify({ name: cleanName }),
      });
      setNewCompanyName("");
      setCompanyMessage({ text: res.message || `Company '${cleanName}' created successfully.`, type: "success" });
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setCompanyMessage({ text: err.message || "Failed to create company.", type: "error" });
    } finally {
      setCreatingCompany(false);
    }
  }

  async function handleDesignateAdmin(e) {
    e.preventDefault();
    if (!selectedAdminCompany || !selectedAdminUser) return;
    setDesignatingAdmin(true);
    setAdminMessage({ text: "", type: "" });
    try {
      const res = await apiRequest(`/platform/companies/${selectedAdminCompany}/admins`, {
        method: "POST",
        body: JSON.stringify({ user_id: parseInt(selectedAdminUser, 10) }),
      });
      setAdminMessage({ text: res.message || "Administrator designated successfully.", type: "success" });
      setSelectedAdminUser("");
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setAdminMessage({ text: err.message || "Failed to designate administrator.", type: "error" });
    } finally {
      setDesignatingAdmin(false);
    }
  }

  async function handleRevokeSessions(targetUserId) {
    setRevokingUserId(targetUserId);
    setSessionMessage({ text: "", type: "" });
    try {
      const res = await apiRequest(`/platform/users/${targetUserId}/revoke-sessions`, {
        method: "POST",
      });
      setSessionMessage({ text: res.message || `Sessions revoked for user ID ${targetUserId}.`, type: "success" });
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setSessionMessage({ text: err.message || "Failed to revoke sessions.", type: "error" });
    } finally {
      setRevokingUserId(null);
    }
  }

  async function handleDeactivateUser(targetUserId) {
    setSessionMessage({ text: "", type: "" });
    try {
      const res = await apiRequest(`/platform/users/${targetUserId}/deactivate`, {
        method: "POST",
      });
      setSessionMessage({ text: res.message || `User ${targetUserId} deactivated.`, type: "success" });
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setSessionMessage({ text: err.message || "Failed to deactivate user.", type: "error" });
    }
  }

  async function handleActivateUser(targetUserId) {
    setSessionMessage({ text: "", type: "" });
    try {
      const res = await apiRequest(`/platform/users/${targetUserId}/activate`, {
        method: "POST",
      });
      setSessionMessage({ text: res.message || `User ${targetUserId} reactivated.`, type: "success" });
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setSessionMessage({ text: err.message || "Failed to reactivate user.", type: "error" });
    }
  }

  async function handleApproveInvitation(invitationId) {
    setApprovingInviteId(invitationId);
    setInviteMessage({ text: "", type: "" });
    try {
      const res = await apiRequest(`/platform/invitations/${invitationId}/approve`, {
        method: "POST",
      });
      setInviteMessage({ text: res.message || `Invitation ${invitationId} approved.`, type: "success" });
      setRefreshKey((k) => k + 1);
    } catch (err) {
      setInviteMessage({ text: err.message || "Failed to approve invitation.", type: "error" });
    } finally {
      setApprovingInviteId(null);
    }
  }

  async function handleLogout() {
    try {
      await apiRequest("/auth/logout", { method: "POST" });
    } catch {
      // Clear session regardless
    } finally {
      onLogout();
    }
  }

  const navItems = [
    { id: "overview", label: "Platform Overview" },
    { id: "companies", label: "Companies / Workspaces" },
    { id: "admins", label: "Company Administrators" },
    { id: "users", label: "All Users" },
    { id: "invitations", label: "Platform Invitations" },
    { id: "sessions", label: "Access & Session Management" },
    { id: "analytics", label: "Platform Analytics" },
    { id: "settings", label: "Platform Settings" },
  ];

  const filteredCompanies = useMemo(() => {
    if (!companySearch.trim()) return companies;
    const q = companySearch.toLowerCase();
    return companies.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        String(c.id).includes(q)
    );
  }, [companies, companySearch]);

  const filteredUsers = useMemo(() => {
    return users.filter((u) => {
      if (userRoleFilter !== "all" && (u.role || "").toLowerCase() !== userRoleFilter.toLowerCase()) {
        return false;
      }
      if (userSearch.trim()) {
        const q = userSearch.toLowerCase();
        const matchName = (u.name || "").toLowerCase().includes(q);
        const matchEmail = (u.email || "").toLowerCase().includes(q);
        const matchCompany = (u.company?.name || "").toLowerCase().includes(q);
        return matchName || matchEmail || matchCompany;
      }
      return true;
    });
  }, [users, userSearch, userRoleFilter]);

  const filteredInvitations = useMemo(() => {
    const now = new Date();
    return invitations.filter((inv) => {
      const isAccepted = Boolean(inv.accepted_at);
      const isRevoked = Boolean(inv.revoked_at);
      const isExpired = !isAccepted && !isRevoked && inv.expires_at && new Date(inv.expires_at) < now;
      const isPending = !isAccepted && !isRevoked && !isExpired;

      if (inviteStatusFilter === "pending" && !isPending) return false;
      if (inviteStatusFilter === "accepted" && !isAccepted) return false;
      if (inviteStatusFilter === "revoked" && !isRevoked) return false;
      if (inviteStatusFilter === "expired" && !isExpired) return false;
      return true;
    });
  }, [invitations, inviteStatusFilter]);

  const candidateUsersForAdmin = useMemo(() => {
    if (!selectedAdminCompany) return [];
    const compId = parseInt(selectedAdminCompany, 10);
    return users.filter((u) => u.company?.id === compId);
  }, [users, selectedAdminCompany]);

  return (
    <div className="platform-shell">
      {/* Sidebar */}
      <aside className="platform-sidebar">
        <div className="platform-brand-area">
          <div className="platform-brand-header">
            <div className="platform-logo-mark">M</div>
            <div>
              <div className="platform-title">MEMORA</div>
              <span className="platform-super-badge">Control Center</span>
            </div>
          </div>
        </div>

        <p className="platform-nav-heading">PLATFORM GOVERNANCE</p>
        <nav className="platform-nav-list">
          {navItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`platform-nav-btn ${tab === item.id ? "active" : ""}`}
              onClick={() => switchTab(item.id)}
            >
              <span>{item.label}</span>
            </button>
          ))}
        </nav>

        <div className="platform-user-card">
          <div className="platform-user-info">
            <div className="platform-user-avatar">
              {(user.name || "S").charAt(0).toUpperCase()}
            </div>
            <div className="platform-user-meta">
              <span className="platform-user-name">{user.name}</span>
              <span className="platform-user-email">{user.email}</span>
            </div>
          </div>
          <button
            type="button"
            className="platform-logout-btn"
            onClick={handleLogout}
          >
            Log Out
          </button>
        </div>
      </aside>

      {/* Main Content Area */}
      <main className="platform-main">
        <header className="platform-topbar">
          <div className="platform-breadcrumb">
            <span>Platform</span> / <strong>{navItems.find((n) => n.id === tab)?.label || "Overview"}</strong>
          </div>

          <div className="platform-topbar-actions">
            <span className="platform-pill gold">SUPER ADMIN</span>
            <button
              type="button"
              className="platform-refresh-btn"
              onClick={() => setRefreshKey((k) => k + 1)}
              title="Refresh platform data"
            >
              Refresh
            </button>
            <button
              type="button"
              className="platform-logout-btn"
              style={{ width: "auto", padding: "6px 12px" }}
              onClick={handleLogout}
            >
              Log out
            </button>
          </div>
        </header>

        <div className="platform-content">
          {loading && !stats && (
            <div style={{ padding: 24, textAlign: "center", color: "#796B72" }}>
              Loading platform data...
            </div>
          )}

          {error && (
            <div className="platform-banner error">
              {error}
            </div>
          )}

          {/* TAB 1: OVERVIEW */}
          {tab === "overview" && (
            <div>
              <div className="platform-page-header">
                <p className="platform-eyebrow">PLATFORM SUPER ADMINISTRATOR CONTROL CENTER</p>
                <h1>Enterprise Governance &amp; Multi-Tenant Management</h1>
                <p className="platform-page-description">
                  Authenticated as designated Platform Owner <strong>{user.email}</strong>. Complete administrative authority over company workspaces, administrator designations, and tenant isolation.
                </p>
              </div>

              {/* KPI Cards */}
              <div className="platform-kpi-grid">
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">TOTAL WORKSPACES</span>
                  <div className="platform-kpi-value">{stats ? stats.total_companies : "—"}</div>
                  <span className="platform-kpi-sub">Active tenant organizations</span>
                </div>
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">CROSS-TENANT USERS</span>
                  <div className="platform-kpi-value">{stats ? stats.total_users : "—"}</div>
                  <span className="platform-kpi-sub">Registered accounts across all companies</span>
                </div>
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">INDEXED DOCUMENTS</span>
                  <div className="platform-kpi-value">{stats ? stats.total_documents : "—"}</div>
                  <span className="platform-kpi-sub">Multi-tenant enterprise knowledge</span>
                </div>
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">QUERY VOLUME</span>
                  <div className="platform-kpi-value">{stats ? stats.total_queries : "—"}</div>
                  <span className="platform-kpi-sub">Telemetry audit records logged</span>
                </div>
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">VERIFIED ANSWER RATE</span>
                  <div className="platform-kpi-value">
                    {stats && stats.total_queries > 0
                      ? `${((stats.verified_queries / stats.total_queries) * 100).toFixed(1)}%`
                      : "100%"}
                  </div>
                  <span className="platform-kpi-sub">Grounded evidence verification</span>
                </div>
              </div>

              {/* Architecture & Isolation Status Card */}
              <div className="platform-card">
                <h2>System Architecture &amp; Tenant Partitioning</h2>
                <p>
                  MEMORA enforces cryptographic tenant separation. Platform Super Admin is detached into dedicated workspace <strong>MEMORA Platform (ID: 8)</strong>, completely isolated from tenant workspaces such as Company 4.
                </p>
                <div style={{ display: "flex", gap: 16, flexWrap: "wrap", fontSize: 13 }}>
                  <div><strong style={{ color: "#796B72" }}>Primary Backend:</strong> FastAPI (Python 3.11)</div>
                  <div><strong style={{ color: "#796B72" }}>Database:</strong> SQLite (Foreign Keys &amp; Migrations Enforced)</div>
                  <div><strong style={{ color: "#796B72" }}>Vector Search:</strong> FAISS Hybrid Retrieval</div>
                  <div><strong style={{ color: "#796B72" }}>Graph Engine:</strong> NetworkX Knowledge Graph</div>
                  <div><strong style={{ color: "#796B72" }}>Platform Scope:</strong> <span className="platform-badge purple">platform (Super Admin)</span></div>
                </div>
              </div>

              {/* Quick Actions */}
              <div className="platform-quick-grid">
                <div className="platform-action-card" onClick={() => switchTab("companies")}>
                  <span className="platform-action-num">ACTION 01</span>
                  <strong className="platform-action-title">Companies &amp; Workspaces</strong>
                  <span className="platform-action-desc">Provision new tenant environments and view resource allocation.</span>
                  <span className="platform-action-link">Open Workspaces →</span>
                </div>
                <div className="platform-action-card" onClick={() => switchTab("admins")}>
                  <span className="platform-action-num">ACTION 02</span>
                  <strong className="platform-action-title">Company Administrators</strong>
                  <span className="platform-action-desc">Designate or elevate users to company workspace administrators.</span>
                  <span className="platform-action-link">Manage Admins →</span>
                </div>
                <div className="platform-action-card" onClick={() => switchTab("users")}>
                  <span className="platform-action-num">ACTION 03</span>
                  <strong className="platform-action-title">Global User Directory</strong>
                  <span className="platform-action-desc">Audit accounts across all companies and inspect email verification.</span>
                  <span className="platform-action-link">View Users →</span>
                </div>
                <div className="platform-action-card" onClick={() => switchTab("invitations")}>
                  <span className="platform-action-num">ACTION 04</span>
                  <strong className="platform-action-title">Platform Invitations</strong>
                  <span className="platform-action-desc">Monitor pending, accepted, and expired workspace invitations.</span>
                  <span className="platform-action-link">Audit Invitations →</span>
                </div>
                <div className="platform-action-card" onClick={() => switchTab("sessions")}>
                  <span className="platform-action-num">ACTION 05</span>
                  <strong className="platform-action-title">Access &amp; Session Management</strong>
                  <span className="platform-action-desc">Revoke active user sessions and manage security tokens.</span>
                  <span className="platform-action-link">Security Governance →</span>
                </div>
                <div className="platform-action-card" onClick={() => switchTab("analytics")}>
                  <span className="platform-action-num">ACTION 06</span>
                  <strong className="platform-action-title">Platform Analytics</strong>
                  <span className="platform-action-desc">Cross-workspace query traffic, latency, and answerability breakdowns.</span>
                  <span className="platform-action-link">Inspect Telemetry →</span>
                </div>
              </div>
            </div>
          )}

          {/* TAB 2: COMPANIES / WORKSPACES */}
          {tab === "companies" && (
            <div>
              <div className="platform-page-header">
                <p className="platform-eyebrow">MULTI-TENANT WORKSPACE MANAGEMENT</p>
                <h1>Companies &amp; Workspaces</h1>
                <p className="platform-page-description">
                  Provision new enterprise workspaces, monitor document allocations, and designate workspace administrators.
                </p>
              </div>

              {/* Provision Company Form */}
              <div className="platform-card">
                <h2>Provision New Company Workspace</h2>
                <p>Create an isolated tenant environment with its own document index, knowledge graph, and member directory.</p>
                {companyMessage.text && (
                  <div className={`platform-banner ${companyMessage.type}`}>
                    {companyMessage.text}
                  </div>
                )}
                <form onSubmit={handleCreateCompany} className="platform-form-row">
                  <input
                    type="text"
                    className="platform-input"
                    placeholder="Enter company or organization name..."
                    value={newCompanyName}
                    onChange={(e) => setNewCompanyName(e.target.value)}
                    disabled={creatingCompany}
                    required
                  />
                  <button
                    type="submit"
                    className="platform-btn platform-btn-primary"
                    disabled={creatingCompany || !newCompanyName.trim()}
                  >
                    {creatingCompany ? "Creating Workspace..." : "Create Company Workspace"}
                  </button>
                </form>
              </div>

              {/* Companies Table */}
              <div className="platform-card">
                <h2>Registered Tenant Organizations ({filteredCompanies.length})</h2>
                <p>Overview of all company workspaces, active members, and ingested knowledge bases.</p>
                <div className="platform-filter-bar">
                  <input
                    type="text"
                    className="platform-input platform-search-input"
                    placeholder="Search by company name or ID..."
                    value={companySearch}
                    onChange={(e) => setCompanySearch(e.target.value)}
                  />
                </div>
                <div className="platform-table-wrap">
                  <table className="platform-table">
                    <thead>
                      <tr>
                        <th>ID</th>
                        <th>Company Name</th>
                        <th>Workspace Type</th>
                        <th>Total Users</th>
                        <th>Documents</th>
                        <th>Designated Administrators</th>
                        <th>Created At</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredCompanies.map((comp) => {
                        const isPlatformWs = comp.id === 8 || comp.name.toLowerCase().includes("platform");
                        return (
                          <tr key={comp.id}>
                            <td><strong>#{comp.id}</strong></td>
                            <td><strong style={{ color: "#30232A" }}>{comp.name}</strong></td>
                            <td>
                              <span className={`platform-badge ${isPlatformWs ? "purple" : "blue"}`}>
                                {isPlatformWs ? "Platform Control" : "Tenant Organization"}
                              </span>
                            </td>
                            <td>{comp.total_users ?? comp.user_count ?? 0} members</td>
                            <td>{comp.total_documents ?? comp.document_count ?? 0} docs</td>
                            <td>
                              {comp.administrators && comp.administrators.length > 0 ? (
                                <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                                  {comp.administrators.map((a) => (
                                    <span key={a.id || a.email} className="platform-badge gray" title={a.email}>
                                      {a.name || a.email}
                                    </span>
                                  ))}
                                </div>
                              ) : (
                                <span style={{ color: "#796B72", fontStyle: "italic" }}>None assigned</span>
                              )}
                            </td>
                            <td>{comp.created_at ? new Date(comp.created_at).toLocaleDateString() : "—"}</td>
                            <td>
                              <button
                                type="button"
                                className="platform-btn platform-btn-secondary"
                                style={{ padding: "4px 8px", fontSize: 11 }}
                                onClick={() => {
                                  setSelectedAdminCompany(String(comp.id));
                                  switchTab("admins");
                                }}
                              >
                                Manage Admins
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* TAB 3: COMPANY ADMINISTRATORS */}
          {tab === "admins" && (
            <div>
              <div className="platform-page-header">
                <p className="platform-eyebrow">ROLE-BASED ACCESS CONTROL GOVERNANCE</p>
                <h1>Company Administrators</h1>
                <p className="platform-page-description">
                  Designate company administrators to manage specific tenant workspaces. Company admins have administrative privileges strictly scoped to their tenant company.
                </p>
              </div>

              {/* Designate Admin Form */}
              <div className="platform-card">
                <h2>Designate Company Administrator</h2>
                <p>Select a company workspace and an existing team member to elevate them to Company Administrator.</p>
                {adminMessage.text && (
                  <div className={`platform-banner ${adminMessage.type}`}>
                    {adminMessage.text}
                  </div>
                )}
                <form onSubmit={handleDesignateAdmin} className="platform-form-row">
                  <select
                    className="platform-select"
                    value={selectedAdminCompany}
                    onChange={(e) => {
                      setSelectedAdminCompany(e.target.value);
                      setSelectedAdminUser("");
                    }}
                    required
                  >
                    <option value="">-- Select Target Company --</option>
                    {companies.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} (ID: {c.id})
                      </option>
                    ))}
                  </select>

                  <select
                    className="platform-select"
                    value={selectedAdminUser}
                    onChange={(e) => setSelectedAdminUser(e.target.value)}
                    disabled={!selectedAdminCompany || candidateUsersForAdmin.length === 0}
                    required
                  >
                    <option value="">
                      {!selectedAdminCompany
                        ? "-- Select Company First --"
                        : candidateUsersForAdmin.length === 0
                          ? "No users in this company"
                          : "-- Select User to Elevate --"}
                    </option>
                    {candidateUsersForAdmin.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.name} ({u.email}) — current: {u.role}
                      </option>
                    ))}
                  </select>

                  <button
                    type="submit"
                    className="platform-btn platform-btn-primary"
                    disabled={designatingAdmin || !selectedAdminCompany || !selectedAdminUser}
                  >
                    {designatingAdmin ? "Elevating User..." : "Designate as Company Admin"}
                  </button>
                </form>
              </div>

              {/* Current Administrators Directory */}
              <div className="platform-card">
                <h2>Company Administrators Directory</h2>
                <p>Audit of all users holding administrative privileges across tenant workspaces.</p>
                <div className="platform-table-wrap">
                  <table className="platform-table">
                    <thead>
                      <tr>
                        <th>Workspace</th>
                        <th>Administrator Name</th>
                        <th>Email Address</th>
                        <th>Role</th>
                        <th>Scope</th>
                        <th>Email Verified</th>
                      </tr>
                    </thead>
                    <tbody>
                      {users
                        .filter((u) => (u.role || "").toLowerCase() === "admin" || (u.role || "").toLowerCase() === "superadmin")
                        .map((admin) => (
                          <tr key={admin.id}>
                            <td>
                              <strong>{admin.company?.name || `Company #${admin.company?.id}`}</strong>{" "}
                              <span style={{ color: "#796B72", fontSize: 11 }}>[ID: {admin.company?.id}]</span>
                            </td>
                            <td style={{ color: "#30232A", fontWeight: 600 }}>{admin.name}</td>
                            <td>{admin.email}</td>
                            <td>
                              <span className={`platform-badge ${admin.is_platform_admin ? "purple" : "blue"}`}>
                                {admin.role}
                              </span>
                            </td>
                            <td>
                              <span className="platform-badge gray">{admin.account_scope || "company"}</span>
                            </td>
                            <td>
                              <span className={`platform-badge ${admin.email_verified ? "green" : "yellow"}`}>
                                {admin.email_verified ? "Verified" : "Unverified"}
                              </span>
                            </td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* TAB 4: ALL USERS */}
          {tab === "users" && (
            <div>
              <div className="platform-page-header">
                <p className="platform-eyebrow">GLOBAL USER DIRECTORY</p>
                <h1>All Users</h1>
                <p className="platform-page-description">
                  Cross-tenant audit of all registered accounts, role scopes, verification statuses, and session versions.
                </p>
              </div>

              {sessionMessage.text && (
                <div className={`platform-banner ${sessionMessage.type}`}>
                  {sessionMessage.text}
                </div>
              )}

              <div className="platform-card">
                <h2>Platform User Accounts ({filteredUsers.length})</h2>
                <p>Filter by name, email, company, or role to audit platform and workspace members.</p>
                <div className="platform-filter-bar">
                  <input
                    type="text"
                    className="platform-input platform-search-input"
                    placeholder="Search by user name, email, or company..."
                    value={userSearch}
                    onChange={(e) => setUserSearch(e.target.value)}
                  />
                  <select
                    className="platform-select"
                    value={userRoleFilter}
                    onChange={(e) => setUserRoleFilter(e.target.value)}
                  >
                    <option value="all">All Roles</option>
                    <option value="superadmin">Superadmin</option>
                    <option value="admin">Admin</option>
                    <option value="member">Member</option>
                  </select>
                </div>

                <div className="platform-table-wrap">
                  <table className="platform-table">
                    <thead>
                      <tr>
                        <th>ID</th>
                        <th>Full Name</th>
                        <th>Email Address</th>
                        <th>Workspace</th>
                        <th>Role</th>
                        <th>Scope</th>
                        <th>Email Status</th>
                        <th>Account Status</th>
                        <th>Session</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredUsers.map((u) => {
                        const isActive = u.is_active !== false;
                        const isSelf = u.id === user.id;
                        return (
                          <tr key={u.id}>
                            <td><strong>#{u.id}</strong></td>
                            <td style={{ color: "#30232A", fontWeight: 600 }}>{u.name}</td>
                            <td>{u.email}</td>
                            <td>
                              {u.company?.name || `Company #${u.company?.id}`}{" "}
                              <span style={{ color: "#796B72", fontSize: 11 }}>[ID: {u.company?.id}]</span>
                            </td>
                            <td>
                              <span className={`platform-badge ${u.is_platform_admin ? "purple" : u.role === "admin" ? "blue" : "gray"}`}>
                                {u.role}
                              </span>
                            </td>
                            <td>
                              <span className="platform-badge gray">{u.account_scope || "company"}</span>
                            </td>
                            <td>
                              <span className={`platform-badge ${u.email_verified ? "green" : "yellow"}`}>
                                {u.email_verified ? "Verified" : "Unverified"}
                              </span>
                            </td>
                            <td>
                              <span className={`platform-badge ${isActive ? "green" : "red"}`}>
                                {isActive ? "Active" : "Deactivated"}
                              </span>
                            </td>
                            <td>
                              <span style={{ fontSize: 11, color: "#796B72" }}>v{u.session_version ?? 1}</span>
                            </td>
                            <td>
                              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                                {!isSelf && (
                                  <>
                                    {isActive ? (
                                      <button
                                        type="button"
                                        className="platform-btn platform-btn-secondary"
                                        style={{ padding: "4px 8px", fontSize: 11, color: "#9b2c26", borderColor: "#f0cfcc" }}
                                        onClick={() => handleDeactivateUser(u.id)}
                                      >
                                        Deactivate
                                      </button>
                                    ) : (
                                      <button
                                        type="button"
                                        className="platform-btn platform-btn-secondary"
                                        style={{ padding: "4px 8px", fontSize: 11, color: "#27643b", borderColor: "#cfe6d5" }}
                                        onClick={() => handleActivateUser(u.id)}
                                      >
                                        Activate
                                      </button>
                                    )}
                                  </>
                                )}
                                <button
                                  type="button"
                                  className="platform-btn platform-btn-danger"
                                  style={{ padding: "4px 8px", fontSize: 11 }}
                                  disabled={revokingUserId === u.id}
                                  onClick={() => handleRevokeSessions(u.id)}
                                >
                                  {revokingUserId === u.id ? "Revoking..." : "Revoke Sessions"}
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* TAB 5: PLATFORM INVITATIONS */}
          {tab === "invitations" && (
            <div>
              <div className="platform-page-header">
                <p className="platform-eyebrow">CROSS-WORKSPACE INVITATION AUDIT</p>
                <h1>Platform Invitations</h1>
                <p className="platform-page-description">
                  Cross-tenant view of team member invitations across all company workspaces.
                </p>
              </div>

              {inviteMessage.text && (
                <div className={`platform-banner ${inviteMessage.type}`}>
                  {inviteMessage.text}
                </div>
              )}

              <div className="platform-card">
                <h2>Invitations Directory ({filteredInvitations.length})</h2>
                <p>Filter invitations by status to track pending onboarding, accepted memberships, or revoked tokens.</p>
                <div className="platform-filter-bar">
                  <select
                    className="platform-select"
                    value={inviteStatusFilter}
                    onChange={(e) => setInviteStatusFilter(e.target.value)}
                  >
                    <option value="all">All Invitation Statuses</option>
                    <option value="pending">Pending Active</option>
                    <option value="accepted">Accepted</option>
                    <option value="revoked">Revoked</option>
                    <option value="expired">Expired</option>
                  </select>
                </div>

                <div className="platform-table-wrap">
                  <table className="platform-table">
                    <thead>
                      <tr>
                        <th>ID</th>
                        <th>Invitee Email</th>
                        <th>Target Company</th>
                        <th>Assigned Role</th>
                        <th>Status</th>
                        <th>Created Date</th>
                        <th>Expires Date</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredInvitations.length === 0 ? (
                        <tr>
                          <td colSpan={8} style={{ textAlign: "center", color: "#796B72", padding: 24 }}>
                            No invitations match the selected criteria.
                          </td>
                        </tr>
                      ) : (
                        filteredInvitations.map((inv) => {
                          const now = new Date();
                          const isAccepted = Boolean(inv.accepted_at);
                          const isRevoked = Boolean(inv.revoked_at);
                          const isExpired = !isAccepted && !isRevoked && inv.expires_at && new Date(inv.expires_at) < now;
                          const isPending = !isAccepted && !isRevoked && !isExpired;

                          return (
                            <tr key={inv.id}>
                              <td><strong>#{inv.id}</strong></td>
                              <td style={{ color: "#30232A", fontWeight: 600 }}>{inv.email}</td>
                              <td>{inv.company_name || `Company #${inv.company_id}`}</td>
                              <td><span className="platform-badge blue">{inv.role}</span></td>
                              <td>
                                {isAccepted && <span className="platform-badge green">Accepted</span>}
                                {isRevoked && <span className="platform-badge gray">Revoked</span>}
                                {isExpired && <span className="platform-badge yellow">Expired</span>}
                                {isPending && <span className="platform-badge purple">Pending</span>}
                              </td>
                              <td>{inv.created_at ? new Date(inv.created_at).toLocaleDateString() : "—"}</td>
                              <td>{inv.expires_at ? new Date(inv.expires_at).toLocaleDateString() : "—"}</td>
                              <td>
                                {isPending ? (
                                  <button
                                    type="button"
                                    className="platform-btn platform-btn-primary"
                                    style={{ padding: "4px 8px", fontSize: 11 }}
                                    disabled={approvingInviteId === inv.id}
                                    onClick={() => handleApproveInvitation(inv.id)}
                                  >
                                    {approvingInviteId === inv.id ? "Approving..." : "Approve"}
                                  </button>
                                ) : (
                                  <span style={{ color: "#796B72", fontSize: 11 }}>Closed</span>
                                )}
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* TAB 6: ACCESS & SESSION MANAGEMENT */}
          {tab === "sessions" && (
            <div>
              <div className="platform-page-header">
                <p className="platform-eyebrow">GLOBAL SECURITY GOVERNANCE</p>
                <h1>Access &amp; Session Management</h1>
                <p className="platform-page-description">
                  Audit active authentication sessions and globally revoke access for any account across the platform.
                </p>
              </div>

              {sessionMessage.text && (
                <div className={`platform-banner ${sessionMessage.type}`}>
                  {sessionMessage.text}
                </div>
              )}

              {/* Session Revocation Tool */}
              <div className="platform-card">
                <h2>Global Session Revocation</h2>
                <p>
                  Revoking sessions increments the user's <code>session_version</code> in the database, immediately invalidating any active JWT cookies and forcing re-authentication.
                </p>
                <div className="platform-table-wrap">
                  <table className="platform-table">
                    <thead>
                      <tr>
                        <th>User</th>
                        <th>Email</th>
                        <th>Workspace</th>
                        <th>Role</th>
                        <th>Status</th>
                        <th>Current Session</th>
                        <th>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {users.map((u) => {
                        const isActive = u.is_active !== false;
                        const isSelf = u.id === user.id;
                        return (
                          <tr key={u.id}>
                            <td style={{ color: "#30232A", fontWeight: 600 }}>{u.name}</td>
                            <td>{u.email}</td>
                            <td>{u.company?.name || `Company #${u.company?.id}`}</td>
                            <td><span className="platform-badge gray">{u.role}</span></td>
                            <td>
                              <span className={`platform-badge ${isActive ? "green" : "red"}`}>
                                {isActive ? "Active" : "Deactivated"}
                              </span>
                            </td>
                            <td><span className="platform-badge blue">v{u.session_version ?? 1}</span></td>
                            <td>
                              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                                {!isSelf && (
                                  <>
                                    {isActive ? (
                                      <button
                                        type="button"
                                        className="platform-btn platform-btn-secondary"
                                        style={{ padding: "4px 8px", fontSize: 11, color: "#9b2c26", borderColor: "#f0cfcc" }}
                                        onClick={() => handleDeactivateUser(u.id)}
                                      >
                                        Deactivate
                                      </button>
                                    ) : (
                                      <button
                                        type="button"
                                        className="platform-btn platform-btn-secondary"
                                        style={{ padding: "4px 8px", fontSize: 11, color: "#27643b", borderColor: "#cfe6d5" }}
                                        onClick={() => handleActivateUser(u.id)}
                                      >
                                        Activate
                                      </button>
                                    )}
                                  </>
                                )}
                                <button
                                  type="button"
                                  className="platform-btn platform-btn-danger"
                                  style={{ padding: "4px 8px", fontSize: 11 }}
                                  disabled={revokingUserId === u.id}
                                  onClick={() => handleRevokeSessions(u.id)}
                                >
                                  {revokingUserId === u.id ? "Revoking..." : "Revoke All Sessions"}
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Security Architecture Cards */}
              <div className="platform-kpi-grid">
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">CSRF PROTECTION</span>
                  <div className="platform-kpi-value" style={{ color: "#047857", fontSize: 20 }}>Active</div>
                  <span className="platform-kpi-sub">Double-submit cookie + X-CSRF-Token</span>
                </div>
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">SESSION TTL</span>
                  <div className="platform-kpi-value" style={{ fontSize: 20 }}>8 Hours</div>
                  <span className="platform-kpi-sub">28,800 seconds expiration</span>
                </div>
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">PASSWORD ENCRYPTION</span>
                  <div className="platform-kpi-value" style={{ fontSize: 20 }}>Bcrypt</div>
                  <span className="platform-kpi-sub">Cost factor 12 rounds</span>
                </div>
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">TENANT ISOLATION</span>
                  <div className="platform-kpi-value" style={{ color: "#047857", fontSize: 20 }}>Enforced</div>
                  <span className="platform-kpi-sub">Physical scope boundary at DB level</span>
                </div>
              </div>
            </div>
          )}

          {/* TAB 7: PLATFORM ANALYTICS */}
          {tab === "analytics" && (
            <div>
              <div className="platform-page-header">
                <p className="platform-eyebrow">CROSS-TENANT TELEMETRY &amp; UTILIZATION</p>
                <h1>Platform Analytics</h1>
                <p className="platform-page-description">
                  Cross-workspace query traffic, evidence grounding verification, and tenant distribution across MEMORA.
                </p>
              </div>

              {/* Telemetry KPI Cards */}
              <div className="platform-kpi-grid">
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">PLATFORM QUERIES</span>
                  <div className="platform-kpi-value">{stats ? stats.total_queries : 0}</div>
                  <span className="platform-kpi-sub">Total questions submitted</span>
                </div>
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">GROUNDED EVIDENCE VERIFIED</span>
                  <div className="platform-kpi-value">{stats ? stats.verified_queries ?? 0 : 0}</div>
                  <span className="platform-kpi-sub">Verified answers</span>
                </div>
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">ANSWERABLE QUERIES</span>
                  <div className="platform-kpi-value">{stats ? stats.answerable_queries ?? 0 : 0}</div>
                  <span className="platform-kpi-sub">Answerable questions</span>
                </div>
                <div className="platform-kpi-card">
                  <span className="platform-kpi-label">TENANT WORKSPACES</span>
                  <div className="platform-kpi-value">{stats ? stats.total_companies : 0}</div>
                  <span className="platform-kpi-sub">Partitioned company tenants</span>
                </div>
              </div>

              {/* Tenant Resource Distribution Table */}
              <div className="platform-card">
                <h2>Workspace Utilization &amp; Query Distribution</h2>
                <p>Telemetry metrics per tenant workspace.</p>
                <div className="platform-table-wrap">
                  <table className="platform-table">
                    <thead>
                      <tr>
                        <th>Workspace Name</th>
                        <th>Company ID</th>
                        <th>Users</th>
                        <th>Documents</th>
                        <th>Queries Handled</th>
                        <th>Partition Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {companies.map((comp) => {
                        const isPlatformWs = comp.id === 8 || comp.name.toLowerCase().includes("platform");
                        const compQueries = stats?.companies?.find((c) => c.id === comp.id)?.query_count ?? 0;
                        return (
                          <tr key={comp.id}>
                            <td><strong style={{ color: "#30232A" }}>{comp.name}</strong></td>
                            <td><strong>#{comp.id}</strong></td>
                            <td>{comp.total_users ?? comp.user_count ?? 0} members</td>
                            <td>{comp.total_documents ?? comp.document_count ?? 0} docs</td>
                            <td>{compQueries} queries</td>
                            <td>
                              <span className={`platform-badge ${isPlatformWs ? "purple" : "green"}`}>
                                {isPlatformWs ? "Platform Isolated" : "Tenant Partitioned"}
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* TAB 8: PLATFORM SETTINGS */}
          {tab === "settings" && (
            <div>
              <div className="platform-page-header">
                <p className="platform-eyebrow">PLATFORM SUPER ADMIN CONFIGURATION</p>
                <h1>Platform Settings</h1>
                <p className="platform-page-description">
                  Platform owner identity, security configuration, and governance parameters. (Ordinary company profile editing and employee invite forms are intentionally omitted from the platform console).
                </p>
              </div>

              {/* Profile Card */}
              <div className="platform-card">
                <h2>Platform Super Administrator Identity</h2>
                <p>System designated platform owner account details.</p>
                <div style={{ display: "grid", gap: 12, maxWidth: 600 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid #E9D9DF" }}>
                    <span style={{ color: "#796B72" }}>Platform Owner Name:</span>
                    <strong style={{ color: "#30232A" }}>{user.name}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid #E9D9DF" }}>
                    <span style={{ color: "#796B72" }}>Designated Email Address:</span>
                    <strong style={{ color: "#30232A" }}>{user.email}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid #E9D9DF" }}>
                    <span style={{ color: "#796B72" }}>Authorization Scope:</span>
                    <span className="platform-badge purple">{user.account_scope || "platform"}</span>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid #E9D9DF" }}>
                    <span style={{ color: "#796B72" }}>Platform Role:</span>
                    <span className="platform-badge purple">{user.role || "superadmin"}</span>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid #E9D9DF" }}>
                    <span style={{ color: "#796B72" }}>Administration Workspace:</span>
                    <strong style={{ color: "#30232A" }}>MEMORA Platform (ID: 8)</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", padding: "8px 0" }}>
                    <span style={{ color: "#796B72" }}>Email Verification Status:</span>
                    <span className="platform-badge green">Verified</span>
                  </div>
                </div>
              </div>

              {/* Security & System Policy */}
              <div className="platform-card">
                <h2>Platform Governance &amp; Multi-Tenant Architecture</h2>
                <p>Active server-side security policies enforced across all API endpoints.</p>
                <div style={{ display: "grid", gap: 12, maxWidth: 600 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid #E9D9DF" }}>
                    <span style={{ color: "#796B72" }}>Designated Super Admin Email:</span>
                    <strong style={{ color: "#30232A" }}>tingareriddhita18@gmail.com</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid #E9D9DF" }}>
                    <span style={{ color: "#796B72" }}>Multi-Tenant Boundary:</span>
                    <span className="platform-badge green">Strictly Isolated from Company 4</span>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid #E9D9DF" }}>
                    <span style={{ color: "#796B72" }}>Session Cookie:</span>
                    <strong style={{ color: "#30232A" }}>memora_session (Signed HMAC-SHA256)</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", padding: "8px 0" }}>
                    <span style={{ color: "#796B72" }}>CSRF Protection:</span>
                    <strong style={{ color: "#30232A" }}>X-CSRF-Token double submit</strong>
                  </div>
                </div>
              </div>

              {/* Logout Action */}
              <div className="platform-card">
                <h2>Session Management</h2>
                <p>Sign out of the Platform Super Administrator console.</p>
                <button
                  type="button"
                  className="platform-btn platform-btn-danger"
                  onClick={handleLogout}
                >
                  Log Out of Platform Console
                </button>
              </div>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}

// ============================================================
// WORKSPACE
// ============================================================

function Workspace({ user, onLogout, onUserUpdated, initialPage = "overview" }) {
  const isAdmin = (user?.role || "").trim().toLowerCase() === "admin" || Boolean(user?.is_platform_admin);
  const effectiveInitialPage = (!isAdmin && initialPage === "settings") ? "overview" : initialPage;
  const [page, setPage] = useState(effectiveInitialPage);
  const [navHistory, setNavHistory] = useState([effectiveInitialPage]);
  const [refreshKey, setRefreshKey] = useState(0);
  const [query, setQuery] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [askElapsedMs, setAskElapsedMs] = useState(0);
  const [askStage, setAskStage] = useState(0);
  const askInFlightRef = useRef(false);

  function navigateTo(newPage) {
    if (newPage === "settings" && !isAdmin) return;
    if (newPage === page) return;
    setNavHistory((prev) => [...prev, newPage]);
    setPage(newPage);
    setError("");
  }

  function handleBack() {
    if (navHistory.length > 1) {
      const nextHistory = navHistory.slice(0, -1);
      const prevPage = nextHistory[nextHistory.length - 1];
      setNavHistory(nextHistory);
      setPage(prevPage);
      setError("");
    } else {
      setPage("overview");
      setNavHistory(["overview"]);
      setError("");
    }
  }

  function handleHome() {
    navigateTo("overview");
  }

  function handleRefresh() {
    if (page === "ask") {
      setQuery("");
      setResult(null);
      setError("");
      setLoading(false);
      setAskElapsedMs(0);
      setAskStage(0);
    } else {
      setRefreshKey((k) => k + 1);
    }
  }

  const baseItems = [
    ["overview", "Overview"],
    ["analytics", "Analytics"],
    ["knowledge", "Knowledge Base"],
    ["ask", "Ask MEMORA"],
    ["graph", "Knowledge Graph"],
    ["experts", "Experts"],
    ["decisions", "Decisions"],
    ["risks", "Risks"],
  ];
  const items = isAdmin ? [...baseItems, ["settings", "Company settings"]] : baseItems;

  useEffect(() => {
    if (!loading) {
      return undefined;
    }
    const startedAt = Date.now();
    const intervalId = window.setInterval(() => {
      setAskElapsedMs(Date.now() - startedAt);
    }, 100);
    return () => {
      window.clearInterval(intervalId);
    };
  }, [loading]);

  async function askMemora(question = query) {
    const trimmed = question.trim();
    if (!trimmed || loading || askInFlightRef.current) {
      return;
    }

    askInFlightRef.current = true;
    navigateTo("ask");
    setQuery(question);
    setResult(null);
    setError("");
    setAskElapsedMs(0);
    setAskStage(0);
    setLoading(true);

    try {
      let streamSucceeded = false;
      let tokensReceived = 0;
      let streamErr = null;
      try {
        await apiStreamRequest("/ask/stream", {
          body: JSON.stringify({ query: trimmed }),
          onEvent: (event, data) => {
            if (event === "token") {
              tokensReceived += 1;
              setAskStage(1);
              setResult((prev) => {
                const currentAnswer = prev?.answer || "";
                return {
                  query: trimmed,
                  answer: currentAnswer + (data?.token || ""),
                  verified: false,
                  sources: prev?.sources || [],
                  num_sources: prev?.num_sources || 0,
                  graph_facts: prev?.graph_facts || [],
                  citations: prev?.citations || [],
                  diagnostics: prev?.diagnostics || {},
                };
              });
            } else if (event === "metadata") {
              setAskStage(1);
              setResult((prev) => ({
                query: trimmed,
                answer: prev?.answer || "",
                verified: false,
                sources: data?.sources || [],
                num_sources: data?.num_sources || 0,
                graph_facts: data?.graph_facts || [],
                citations: data?.citations || [],
                answerability: data?.answerability,
                missing_aspects: data?.missing_aspects,
                diagnostics: prev?.diagnostics || {},
              }));
            } else if (event === "verification") {
              setAskStage(2);
              setResult((prev) => ({
                ...(prev || {}),
                verified: Boolean(data?.verified),
                verification_confidence: data?.confidence || "LOW",
                verification_reason: data?.reason || "",
                answerability: data?.answerability || prev?.answerability,
              }));
            } else if (event === "done") {
              setAskStage(3);
              streamSucceeded = true;
              setResult(data);
            }
          },
        });
      } catch (err) {
        streamErr = err;
      }

      // Safe fallback: ONLY fall back to /ask if streaming is unsupported by the client environment
      // (e.g. 404 or missing ReadableStream), AND zero tokens/events were received.
      // Never fall back on rate limits (429), auth issues (401/403), or validation errors (422)
      // because duplicate fallback requests severely amplify rate limits and quota usage.
      if (!streamSucceeded && tokensReceived === 0) {
        const isRateLimit =
          streamErr?.status === 429 ||
          (typeof streamErr?.message === "string" && /rate limit/i.test(streamErr.message));
        const isClientOrAuth =
          streamErr?.status === 401 ||
          streamErr?.status === 403 ||
          streamErr?.status === 422;
        const isStreamUnsupported =
          streamErr?.status === 404 ||
          (typeof streamErr?.message === "string" &&
            /streaming not supported/i.test(streamErr.message));

        if (!isRateLimit && !isClientOrAuth && isStreamUnsupported) {
          const data = await apiRequest("/ask", {
            method: "POST",
            body: JSON.stringify({
              query: trimmed,
            }),
          });
          setResult(data);
        } else if (streamErr) {
          throw streamErr;
        }
      }
    } catch (err) {
      setError(err.message);
    } finally {
      askInFlightRef.current = false;
      setLoading(false);
    }
  }

  async function logout() {
    try {
      await apiRequest("/auth/logout", {
        method: "POST",
      });
    } catch (err) {
      // Clear client session state even if network logout fails.
      void err;
    } finally {
      onLogout();
    }
  }

  const isAskRateLimited = Boolean(
    result?.diagnostics?.rate_limited ||
      (typeof result?.diagnostics?.fallback_reason === "string" &&
        /rate limit|quota/i.test(result.diagnostics.fallback_reason)) ||
      (typeof result?.verification_reason === "string" &&
        /rate limit|quota/i.test(result.verification_reason))
  );

  return (
    <div className="workspace-shell">
      <aside className="workspace-sidebar">
        <Brand />

        <p className="nav-heading">
          COMPANY WORKSPACE
        </p>

        <nav className="workspace-nav">
          {items.map(([id, label]) => (
            <button
              key={id}
              type="button"
              className={`workspace-nav-item ${
                page === id ? "active" : ""
              }`}
              onClick={() => {
                navigateTo(id);
              }}
            >
              <span className="nav-indicator" />
              {label}
            </button>
          ))}
        </nav>

        <div className="workspace-account">
          <div className="account-avatar">
            {(user.name || "A").charAt(0).toUpperCase()}
          </div>

          <div className="account-details">
            <strong>{user.name}</strong>
            <span>
              {user.is_platform_admin || user.account_scope === "platform"
                ? "Platform Super Admin"
                : `${user.role} · ${user.company?.name}`}
            </span>
          </div>

          <button
            type="button"
            className="logout-button"
            onClick={logout}
          >
            Log out
          </button>
        </div>
      </aside>

      <main className="workspace-main">
        <header className="workspace-topbar">
          <div className="topbar-left">
            <div className="topbar-nav-controls" role="toolbar" aria-label="Workspace Navigation">
              <button
                type="button"
                className="topbar-nav-btn"
                onClick={handleBack}
                title="Go back to previous page"
                aria-label="Back"
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M19 12H5M12 19l-7-7 7-7"/>
                </svg>
                <span>Back</span>
              </button>

              <button
                type="button"
                className="topbar-nav-btn"
                onClick={handleHome}
                title="Return to Workspace Overview"
                aria-label="Home"
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>
                  <polyline points="9 22 9 12 15 12 15 22"/>
                </svg>
                <span>Home</span>
              </button>

              <button
                type="button"
                className="topbar-nav-btn"
                onClick={handleRefresh}
                title={page === "ask" ? "Reset search query and conversation" : "Refresh active view data"}
                aria-label="Refresh"
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="23 4 23 10 17 10"/>
                  <polyline points="1 20 1 14 7 14"/>
                  <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>
                </svg>
                <span>Refresh</span>
              </button>
            </div>

            <div className="topbar-breadcrumb-wrap">
              <span className="breadcrumb">
                {user.company?.name} /
              </span>{" "}
              <strong>
                {items.find(([id]) => id === page)?.[1]}
              </strong>
            </div>
          </div>

          <span className="workspace-label">
            COMPANY WORKSPACE
          </span>
        </header>

        <div className="workspace-content">
          {/* OVERVIEW */}
          {page === "overview" && (
            <>
              <div className="page-heading">
                <p className="eyebrow">
                  ORGANIZATIONAL INTELLIGENCE
                </p>

                <h1>Welcome, {user.name}</h1>

                <p className="page-description">
                  Your workspace for enterprise knowledge and evidence.
                </p>
              </div>

              <form
                className="overview-search"
                onSubmit={(event) => {
                  event.preventDefault();
                  askMemora();
                }}
              >
                <input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Ask MEMORA a question..."
                />

                <button
                  type="submit"
                  disabled={loading || !query.trim()}
                >
                  Search
                </button>
              </form>

              <div className="overview-grid">
                {[
                  [
                    "01",
                    "Analytics",
                    "Query volume, latency, verification rates and insights.",
                    "analytics",
                  ],
                  [
                    "02",
                    "Knowledge Base",
                    "Upload and manage enterprise documents.",
                    "knowledge",
                  ],
                  [
                    "03",
                    "Ask MEMORA",
                    "Search indexed enterprise documents.",
                    "ask",
                  ],
                  [
                    "04",
                    "Knowledge Graph",
                    "Explore connected organizational knowledge.",
                    "graph",
                  ],
                  ...(isAdmin
                    ? [
                        [
                          "05",
                          "Company settings",
                          "Manage your workspace.",
                          "settings",
                        ],
                      ]
                    : []),
                ].map(([number, title, description, target]) => (
                  <button
                    type="button"
                    className="overview-card"
                    key={target}
                    onClick={() => navigateTo(target)}
                  >
                    <span className="card-number">
                      {number}
                    </span>

                    <h3>{title}</h3>
                    <p>{description}</p>

                    <span className="card-link">
                      Open section →
                    </span>
                  </button>
                ))}
              </div>
            </>
          )}


          {/* ASK MEMORA */}
          {page === "ask" && (
            <>
              <div className="page-heading">
                <p className="eyebrow">
                  RETRIEVAL-AUGMENTED GENERATION
                </p>

                <h1>Ask MEMORA</h1>

                <p className="page-description">
                  Ask a question and inspect the retrieved evidence.
                </p>
              </div>

              <form
                className="ask-search"
                onSubmit={(event) => {
                  event.preventDefault();
                  askMemora();
                }}
              >
                <input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  disabled={loading}
                  placeholder="Ask about your enterprise knowledge..."
                />

                <button
                  type="submit"
                  disabled={loading || !query.trim()}
                >
                  {loading ? "Processing..." : "Ask"}
                </button>
              </form>

              {loading && !result?.answer && (
                <div className="feedback-panel ask-loading-panel" aria-live="polite" aria-busy="true">
                  <div className="ask-loading-header">
                    <h3>Searching &amp; verifying enterprise knowledge</h3>
                    <span className="ask-elapsed-chip">
                      {(askElapsedMs / 1000).toFixed(1)}s
                    </span>
                  </div>
                  <p>
                    Running hybrid retrieval, citation synthesis, and factual verification before displaying the answer.
                  </p>
                  <ul className="ask-stage-list">
                    {[
                      "Retrieving FAISS, BM25 & Knowledge Graph evidence",
                      "Synthesizing grounded answer with citations",
                      "Verifying claims against retrieved evidence",
                    ].map((label, idx) => (
                      <li
                        key={label}
                        className={
                          idx < askStage
                            ? "done"
                            : idx === askStage
                              ? "active"
                              : ""
                        }
                      >
                        <span className="ask-stage-dot" aria-hidden="true" />
                        <span>{label}</span>
                      </li>
                    ))}
                  </ul>
                  <div className="loading-bar" />
                </div>
              )}

              {error && (
                <div className="feedback-panel error-panel">
                  <h3>Unable to complete your request</h3>
                  <p>{error}</p>
                </div>
              )}

              {!result && !loading && !error && (
                <div className="suggestions">
                  <h2>Suggested questions</h2>

                  {[
                    "What must be completed before an enterprise Private deployment upgrade begins?",
                    "What does the backup and restore strategy cover?",
                    "How should an upgrade rollback be prepared?",
                  ].map((question) => (
                    <button
                      type="button"
                      className="suggestion"
                      key={question}
                      disabled={loading}
                      onClick={() => askMemora(question)}
                    >
                      <span>{question}</span>
                      <span>→</span>
                    </button>
                  ))}
                </div>
              )}

              {result && (
                <div className="answer-layout">
                  <article className="answer-card">
                    <div className="section-heading">
                      <div className="section-heading-title">
                        <h2>Answer</h2>
                        {loading && (
                          <span className="streaming-indicator" aria-live="polite">
                            <span className="streaming-pulse" />
                            {askStage === 2 ? "Verifying claims..." : "Synthesizing answer..."}
                          </span>
                        )}
                      </div>

                      <div className="answer-badge-group">
                        {Number.isFinite(result.diagnostics?.timings_ms?.total_ms) ? (
                          <span
                            className="timing-chip"
                            title={`Retrieval ${Math.round(result.diagnostics.timings_ms.retrieval_total_ms ?? 0)}ms · Generation ${Math.round(result.diagnostics.timings_ms.generation_ms ?? 0)}ms · Verification ${Math.round(result.diagnostics.timings_ms.verification_ms ?? 0)}ms`}
                          >
                            {(result.diagnostics.timings_ms.total_ms / 1000).toFixed(2)}s
                          </span>
                        ) : loading ? (
                          <span className="timing-chip" title="Elapsed time">
                            {(askElapsedMs / 1000).toFixed(1)}s
                          </span>
                        ) : null}
                        {(() => {
                          if (loading) {
                            return (
                              <span className="status-badge status-streaming">
                                {askStage === 2 ? "Verifying" : "Streaming"}
                              </span>
                            );
                          }
                          if (result.verified) {
                            const isPartial =
                              result.answerability === "PARTIALLY_ANSWERABLE" ||
                              result.verification_confidence === "MEDIUM";
                            return (
                              <span
                                className={`status-badge ${
                                  isPartial ? "status-partially-verified" : "status-verified"
                                }`}
                              >
                                {isPartial ? "Partially Verified" : "Verified"}
                              </span>
                            );
                          }
                          if (isAskRateLimited) {
                            return (
                              <span className="status-badge status-ratelimited">
                                Rate Limited
                              </span>
                            );
                          }
                          if (
                            result.answerability === "NOT_ANSWERABLE" ||
                            result.num_sources === 0 ||
                            (typeof result.answer === "string" &&
                              result.answer.includes("could not verify a sufficiently supported answer"))
                          ) {
                            return (
                              <span className="status-badge status-insufficient">
                                Insufficient Evidence
                              </span>
                            );
                          }
                          return (
                            <span className="status-badge status-unverified">
                              Unverified
                            </span>
                          );
                        })()}
                      </div>
                    </div>

                    <p className="submitted-question">
                      {result.query || query}
                    </p>

                    <div className="markdown-answer">
                      {(() => {
                        const linkifyCitations = (nodes) =>
                          React.Children.map(nodes, (node, nodeIdx) => {
                            if (typeof node !== "string") {
                              if (React.isValidElement(node) && node.props?.children) {
                                return React.cloneElement(node, {
                                  key: node.key ?? nodeIdx,
                                  children: linkifyCitations(node.props.children),
                                });
                              }
                              return node;
                            }

                            return node
                              .split(/(\[?(?:Evidence|Graph\s+Fact)\s+\d+\]?)/gi)
                              .map((part, index) => {
                                const evMatch = part.match(
                                  /^\[?Evidence\s+(\d+)\]?$/i,
                                );
                                if (evMatch) {
                                  const num = Number(evMatch[1]);
                                  return (
                                    <a
                                      key={`ev-${num}-${index}`}
                                      className="citation-link"
                                      href={`#evidence-${num}`}
                                      onClick={(event) => {
                                        event.preventDefault();
                                        const target = document.getElementById(
                                          `evidence-${num}`,
                                        );
                                        if (target) {
                                          target.open = true;
                                          target.scrollIntoView({
                                            behavior: "smooth",
                                            block: "center",
                                          });
                                        }
                                      }}
                                    >
                                      {part}
                                    </a>
                                  );
                                }

                                const gfMatch = part.match(
                                  /^\[?Graph\s+Fact\s+(\d+)\]?$/i,
                                );
                                if (gfMatch) {
                                  const num = Number(gfMatch[1]);
                                  return (
                                    <a
                                      key={`gf-${num}-${index}`}
                                      className="citation-link citation-link-graph"
                                      href={`#graph-fact-${num}`}
                                      onClick={(event) => {
                                        event.preventDefault();
                                        const target = document.getElementById(
                                          `graph-fact-${num}`,
                                        );
                                        if (target) {
                                          target.open = true;
                                          target.scrollIntoView({
                                            behavior: "smooth",
                                            block: "center",
                                          });
                                        }
                                      }}
                                    >
                                      {part}
                                    </a>
                                  );
                                }

                                return part;
                              });
                          });

                        return (
                          <ReactMarkdown
                            remarkPlugins={[remarkGfm]}
                            components={{
                              h1: ({ children }) => <h2>{children}</h2>,
                              p: ({ children }) => <p>{linkifyCitations(children)}</p>,
                              li: ({ children }) => <li>{linkifyCitations(children)}</li>,
                              td: ({ children }) => <td>{linkifyCitations(children)}</td>,
                              th: ({ children }) => <th>{linkifyCitations(children)}</th>,
                            }}
                          >
                            {(result.answer || "")
                              .replace(/^\s*#{1,3}\s*Answer\s*\n*/i, "")
                              .replace(/^\s*Answer\s+/i, "")
                              .trim()}
                          </ReactMarkdown>
                        );
                      })()}
                    </div>

                    {isAskRateLimited ? (
                      <div className="rag-rate-limit-banner" role="alert">
                        <div className="rag-rate-limit-title">
                          <span className="rag-rate-limit-icon">⏳</span>
                          <strong>LLM synthesis temporarily paused</strong>
                        </div>
                        <p>
                          Groq rate limit was reached. MEMORA has preserved your retrieved evidence sources
                          and Knowledge Graph facts below. You can inspect the retrieved evidence directly,
                          or retry your question in a few moments.
                        </p>
                      </div>
                    ) : result.diagnostics?.fallback_used &&
                      result.diagnostics?.fallback_reason ? (
                      <div className="rag-diagnostic-banner" role="alert">
                        <strong>LLM synthesis diagnostic</strong>
                        <span>{result.diagnostics.fallback_reason}</span>
                      </div>
                    ) : null}

                    {result.verification_reason && !isAskRateLimited && (
                      <p className="verification-note">
                        {result.verification_reason}
                      </p>
                    )}
                  </article>

                  <aside className="evidence-card">
                    <h2>Evidence sources</h2>

                    <p className="evidence-count">
                      {(result.sources ?? []).length} sources retrieved
                      {(result.graph_facts ?? []).length > 0
                        ? ` · ${result.graph_facts.length} KG facts`
                        : ""}
                    </p>

                    {(result.sources ?? []).map((source, index) => (
                      <details
                        className="evidence-item"
                        key={source.evidence_id || index}
                        id={`evidence-${index + 1}`}
                      >
                        <summary>
                          {source.evidence_id || `Evidence ${index + 1}`}

                          <strong>{source.title || "Source document"}</strong>
                        </summary>

                        {(source.doc_id || source.chunk_id) && (
                          <div className="evidence-meta-line">
                            {source.doc_id ? `Doc: ${source.doc_id}` : ""}
                            {source.chunk_id ? ` · Chunk: ${source.chunk_id}` : ""}
                          </div>
                        )}

                        <p>{source.content || "No source content available."}</p>
                      </details>
                    ))}

                    {(result.graph_facts ?? []).length > 0 && (
                      <div className="kg-facts-section">
                        <h3>Knowledge Graph facts</h3>
                        {result.graph_facts.map((fact, index) => {
                          const factNum = index + 1;
                          return (
                            <details
                              className="evidence-item"
                              key={fact.graph_fact_id || fact.relationship_id || index}
                              id={`graph-fact-${factNum}`}
                            >
                              <summary>
                                {fact.graph_fact_id || `Graph Fact ${factNum}`}
                                <strong>
                                  {fact.source} --{fact.relationship}--&gt; {fact.target}
                                </strong>
                              </summary>
                              <div className="evidence-meta-line">
                                {fact.relationship_id ? `Edge: ${fact.relationship_id}` : ""}
                                {fact.source_entity_id
                                  ? ` · Entity: ${fact.source_entity_id}`
                                  : ""}
                                {fact.source_doc_id ? ` · Doc: ${fact.source_doc_id}` : ""}
                              </div>
                              <p>{fact.evidence || fact.source_document || "Verified Knowledge Graph relationship."}</p>
                            </details>
                          );
                        })}
                      </div>
                    )}
                  </aside>
                </div>
              )}
            </>
          )}


          {/* OTHER WORKSPACE SECTIONS */}
          {page === "analytics" && (
            <AnalyticsErrorBoundary onRetry={() => setRefreshKey((k) => k + 1)}>
              <AnalyticsDashboard user={user} key={`analytics-${refreshKey}`} />
            </AnalyticsErrorBoundary>
          )}
          {page === "knowledge" && <KnowledgeBase user={user} key={`knowledge-${refreshKey}`} />}
          {page === "graph" && <KnowledgeGraph key={`graph-${refreshKey}`} />}
          {page === "experts" && <Experts key={`experts-${refreshKey}`} />}
          {page === "decisions" && <Decisions key={`decisions-${refreshKey}`} />}
          {page === "risks" && <Risks key={`risks-${refreshKey}`} />}
          {page === "settings" && <CompanySettings user={user} onUserUpdated={onUserUpdated} key={`settings-${refreshKey}`} />}
          {page !== "overview" &&
            page !== "analytics" &&
            page !== "knowledge" &&
            page !== "ask" &&
            page !== "graph" &&
            page !== "experts" &&
            page !== "decisions" &&
            page !== "risks" &&
            page !== "settings" && (
            <section>
              <div className="page-heading">
                <p className="eyebrow">
                  COMPANY KNOWLEDGE
                </p>

                <h1>
                  {items.find(([id]) => id === page)?.[1]}
                </h1>

                <p className="page-description">
                  {page === "settings"
                    ? "Your company profile and workspace information."
                    : "This module will be connected to its backend as the integration becomes available."}
                </p>
              </div>

              {page === "settings" ? (
                <div className="placeholder-panel">
                  <span className="placeholder-label">
                    COMPANY PROFILE
                  </span>

                  <h2>{user.company?.name}</h2>
                  <p>Administrator: {user.name}</p>
                  <p>Account email: {user.email}</p>
                  <p>Role: {user.role}</p>
                </div>
              ) : (
                <div className="placeholder-panel">
                  <span className="placeholder-label">
                    INTEGRATION PENDING
                  </span>

                  <h2>This module is not connected yet.</h2>

                  <p>
                    This section will show real company data when
                    its backend integration is ready. No sample
                    records are shown as real data.
                  </p>
                </div>
              )}
            </section>
          )}
        </div>

        <footer className="app-footer">
          MEMORA · {user.company?.name}
          <span>Evidence-led enterprise knowledge</span>
        </footer>
      </main>
    </div>
  );
}

// ============================================================
// APPLICATION ROUTES AND SESSION CHECKING
// ============================================================

function AppRoutes() {
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(true);

  const location = useLocation();

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
    });
    return () => {
      setUnauthorizedHandler(null);
    };
  }, []);

  useEffect(() => {
    let active = true;

    apiRequest("/auth/me", { skipUnauthorizedHandler: true })
      .then((data) => {
        if (active) setUser(data.user);
      })
      .catch((err) => {
        if (!active) return;
        // Only invalidate session on explicit 401 Unauthorized.
        // Do not treat transient network errors (status 0) or 5xx cold starts as logout.
        if (err?.status === 401) {
          setUser(null);
        } else {
          console.warn("Transient /auth/me check warning:", err?.message || err);
        }
      })
      .finally(() => {
        if (active) setChecking(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const isPlatformUser = Boolean(
    user && (user.is_platform_admin || user.account_scope === "platform" || (user.role || "").trim().toLowerCase() === "superadmin")
  );
  const homeTarget = isPlatformUser ? "/platform" : "/app";

  // Wait for session validation before deciding access to /app or /platform.
  if (checking && (location.pathname === "/app" || location.pathname.startsWith("/platform"))) {
    return (
      <div className="page-loading">
        Loading...
      </div>
    );
  }

  return (
    <Routes>
      <Route
        path="/"
        element={<Landing />}
      />

      <Route
        path="/signup"
        element={
          user
            ? <Navigate to={homeTarget} replace />
            : <SignUp />
        }
      />

      <Route
        path="/login"
        element={
          user
            ? <Navigate to={homeTarget} replace />
            : <Login onAuthenticated={setUser} />
        }
      />

      <Route
        path="/verify-email"
        element={<VerifyEmail />}
      />

      <Route
        path="/forgot-password"
        element={
          user
            ? <Navigate to={homeTarget} replace />
            : <ForgotPassword />
        }
      />

      <Route
        path="/reset-password"
        element={<ResetPassword />}
      />

      <Route
        path="/accept-invite"
        element={<AcceptInvite />}
      />

      {/* DEDICATED PLATFORM CONTROL CENTER ROUTE */}
      <Route
        path="/platform"
        element={
          <ProtectedRoute user={user} checking={checking}>
            {isPlatformUser ? (
              <PlatformControlCenter
                user={user}
                onLogout={() => {
                  setUser(null);
                  window.location.replace("/login");
                }}
              />
            ) : (
              <Navigate to="/app" replace />
            )}
          </ProtectedRoute>
        }
      />

      {/* COMPANY WORKSPACE ROUTE */}
      <Route
        path="/app"
        element={
          <ProtectedRoute
            user={user}
            checking={checking}
          >
            {isPlatformUser ? (
              <Navigate to="/platform" replace />
            ) : (
              <Workspace
                key="app"
                user={user}
                onUserUpdated={setUser}
                onLogout={() => {
                  setUser(null);
                  window.location.replace("/login");
                }}
              />
            )}
          </ProtectedRoute>
        }
      />

      <Route
        path="/decisions"
        element={
          <ProtectedRoute user={user} checking={checking}>
            {isPlatformUser ? (
              <Navigate to="/platform" replace />
            ) : (
              <Workspace
                key="decisions"
                initialPage="decisions"
                user={user}
                onUserUpdated={setUser}
                onLogout={() => {
                  setUser(null);
                  window.location.replace("/login");
                }}
              />
            )}
          </ProtectedRoute>
        }
      />

      <Route
        path="/experts"
        element={
          <ProtectedRoute user={user} checking={checking}>
            {isPlatformUser ? (
              <Navigate to="/platform" replace />
            ) : (
              <Workspace
                key="experts"
                initialPage="experts"
                user={user}
                onUserUpdated={setUser}
                onLogout={() => {
                  setUser(null);
                  window.location.replace("/login");
                }}
              />
            )}
          </ProtectedRoute>
        }
      />

      <Route
        path="/risks"
        element={
          <ProtectedRoute user={user} checking={checking}>
            {isPlatformUser ? (
              <Navigate to="/platform" replace />
            ) : (
              <Workspace
                key="risks"
                initialPage="risks"
                user={user}
                onUserUpdated={setUser}
                onLogout={() => {
                  setUser(null);
                  window.location.replace("/login");
                }}
              />
            )}
          </ProtectedRoute>
        }
      />

      <Route
        path="/analytics"
        element={
          <ProtectedRoute user={user} checking={checking}>
            {isPlatformUser ? (
              <Navigate to="/platform?tab=analytics" replace />
            ) : (
              <Workspace
                key="analytics"
                initialPage="analytics"
                user={user}
                onUserUpdated={setUser}
                onLogout={() => {
                  setUser(null);
                  window.location.replace("/login");
                }}
              />
            )}
          </ProtectedRoute>
        }
      />

      <Route
        path="/knowledge"
        element={
          <ProtectedRoute user={user} checking={checking}>
            {isPlatformUser ? (
              <Navigate to="/platform" replace />
            ) : (
              <Workspace
                key="knowledge"
                initialPage="knowledge"
                user={user}
                onUserUpdated={setUser}
                onLogout={() => {
                  setUser(null);
                  window.location.replace("/login");
                }}
              />
            )}
          </ProtectedRoute>
        }
      />

      <Route
        path="/settings"
        element={
          <ProtectedRoute user={user} checking={checking}>
            {isPlatformUser ? (
              <Navigate to="/platform?tab=settings" replace />
            ) : ((user?.role || "").trim().toLowerCase() === "admin") ? (
              <Workspace
                key="settings"
                initialPage="settings"
                user={user}
                onUserUpdated={setUser}
                onLogout={() => {
                  setUser(null);
                  window.location.replace("/login");
                }}
              />
            ) : (
              <Navigate to="/app" replace />
            )}
          </ProtectedRoute>
        }
      />

      <Route
        path="*"
        element={<Navigate to={user ? homeTarget : "/"} replace />}
      />
    </Routes>
  );
}

// ============================================================
// MAIN APP
// ============================================================

export default function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  );
}