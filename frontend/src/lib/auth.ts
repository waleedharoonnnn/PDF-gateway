import { useCallback, useEffect, useState } from 'react'
import { ApiError, SIGNED_OUT_EVENT, api, type Me } from '../api/client'

export type AuthState =
  | { status: 'loading' }
  | { status: 'signed-out' }
  | { status: 'unreachable' } // the API could not be asked: never treated as signed in
  | { status: 'signed-in'; me: Me }

export interface Auth {
  state: AuthState
  signedIn: (me: Me) => void
  logOut: () => Promise<void>
  retry: () => void
}

/** Who is signed in. Any API answer "not signed in" returns to the login screen. */
export function useAuth(): Auth {
  const [state, setState] = useState<AuthState>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    api
      .me(controller.signal)
      .then((me) => setState({ status: 'signed-in', me }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        if (error instanceof ApiError && error.status === 401) setState({ status: 'signed-out' })
        else setState({ status: 'unreachable' })
      })
    return () => controller.abort()
  }, [attempt])

  useEffect(() => {
    const onSignedOut = () => setState({ status: 'signed-out' })
    window.addEventListener(SIGNED_OUT_EVENT, onSignedOut)
    return () => window.removeEventListener(SIGNED_OUT_EVENT, onSignedOut)
  }, [])

  const signedIn = useCallback((me: Me) => setState({ status: 'signed-in', me }), [])
  const retry = useCallback(() => {
    setState({ status: 'loading' })
    setAttempt((n) => n + 1)
  }, [])
  const logOut = useCallback(async () => {
    try {
      await api.logOut()
    } finally {
      setState({ status: 'signed-out' })
    }
  }, [])
  return { state, signedIn, logOut, retry }
}
