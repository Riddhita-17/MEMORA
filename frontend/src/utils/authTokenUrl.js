/**
 * Safe URL query extraction and password confirmation helpers for auth flows.
 */

export function extractTokenFromSearch(search) {
  if (!search || typeof search !== "string") return "";
  const params = new URLSearchParams(search);
  return (params.get("token") || "").trim();
}

export function validateNewPasswordPair(password, confirmPassword) {
  if (!password || password.length < 8 || password.length > 72) {
    return "Password must be between 8 and 72 characters.";
  }
  if (password !== confirmPassword) {
    return "Passwords do not match.";
  }
  return "";
}
