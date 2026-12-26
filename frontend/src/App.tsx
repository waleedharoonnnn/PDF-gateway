import { useEffect, useMemo } from 'react'
import { AccountContext } from './components/account'
import { Header } from './components/Header'
import ui from './components/ui.module.css'
import { useAuth } from './lib/auth'
import { navigate, parseRoute, UPLOAD_HREF, useHash } from './lib/route'
import { SignInDialog } from './login/SignInDialog'
import { StartScreen } from './login/StartScreen'
import { ReportScreen } from './report/ReportScreen'
import { UploadScreen } from './upload/UploadScreen'
import styles from './upload/UploadScreen.module.css'

export default function App() {
  const auth = useAuth()
  const route = parseRoute(useHash())
  const key = route.name === 'report' ? route.id : route.name
  const signedIn = auth.state.status === 'signed-in' ? auth.state.me : null
  const account = useMemo(
    () => (signedIn ? { me: signedIn, logOut: () => void auth.logOut() } : null),
    [signedIn, auth],
  )

  useEffect(() => {
    window.scrollTo(0, 0)
    document.title = route.name === 'report' ? 'Report · PDF Gateway' : 'PDF Gateway'
  }, [key, route.name])

  if (auth.state.status === 'loading') {
    return <div className={styles.screen} aria-busy="true" />
  }
  if (auth.state.status === 'unreachable') {
    return (
      <div className={styles.screen}>
        <Header>{null}</Header>
        <main className={styles.main}>
          <h1 className={styles.title}>We couldn’t reach the checker</h1>
          <div>
            <button type="button" className={`${ui.button} ${ui.large} ${ui.primary}`} onClick={auth.retry}>
              Try again
            </button>
          </div>
        </main>
      </div>
    )
  }
  if (signedIn === null) {
    return <StartScreen key="start" onSignedIn={auth.signedIn} />
  }
  if (route.name === 'signup') {
    // A guest who chose "Sign up": the pop-up over the upload screen. They keep their checks.
    if (signedIn.kind === 'user') return <GoTo href={UPLOAD_HREF} />
    return (
      <AccountContext.Provider value={account}>
        <div inert>
          <UploadScreen key="upload" />
        </div>
        <SignInDialog
          initialMode="signup"
          onSignedIn={(me) => {
            auth.signedIn(me)
            navigate(UPLOAD_HREF)
          }}
          onClose={() => navigate(UPLOAD_HREF)}
        />
      </AccountContext.Provider>
    )
  }
  return (
    <AccountContext.Provider value={account}>
      {route.name === 'report' ? <ReportScreen id={route.id} /> : <UploadScreen key="upload" />}
    </AccountContext.Provider>
  )
}

function GoTo({ href }: { href: string }) {
  useEffect(() => navigate(href), [href])
  return null
}
