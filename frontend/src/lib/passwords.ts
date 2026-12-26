// The sign-up password rules, shown as a checklist that ticks as you type. The server
// checks the same list (backend/app/auth.py check_password), so the form is a help, not
// the gate. Logging in checks none of them.

export const MIN_PASSWORD = 8
export const MAX_PASSWORD = 128

export interface PasswordRule {
  id: 'length' | 'letter' | 'number' | 'email'
  label: string
  met: boolean
}

export function passwordRules(password: string, email: string): PasswordRule[] {
  const sameAsEmail = password.trim() !== '' && password.trim().toLowerCase() === email.trim().toLowerCase()
  return [
    { id: 'length', label: `At least ${MIN_PASSWORD} characters`, met: password.length >= MIN_PASSWORD },
    { id: 'letter', label: 'A letter', met: /\p{L}/u.test(password) },
    { id: 'number', label: 'A number', met: /\p{Nd}/u.test(password) },
    { id: 'email', label: 'Not the same as your email', met: password !== '' && !sameAsEmail },
  ]
}

/** What stops sign-up, in the order to say it; null when the form can be sent. */
export function signUpProblem(email: string, password: string, confirm: string): string | null {
  if (!/^\S+@\S+\.\S+$/.test(email.trim())) return 'Enter your email address.'
  if (!password) return 'Enter a password.'
  if (password.length > MAX_PASSWORD) return `Use a password of at most ${MAX_PASSWORD} characters.`
  const missing = passwordRules(password, email).find((rule) => !rule.met)
  if (missing) return 'The password does not meet every rule yet.'
  if (confirm !== password) return 'The two passwords do not match.'
  return null
}

/** What stops sign-in (the design's wording); null when the form can be sent. */
export function signInProblem(email: string, password: string): string | null {
  if (!/^\S+@\S+\.\S+$/.test(email.trim())) return 'Enter your email address.'
  if (!password) return 'Enter your password.'
  return null
}
