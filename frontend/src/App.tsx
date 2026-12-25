import { useEffect } from 'react'
import { parseRoute, useHash } from './lib/route'
import { ReportScreen } from './report/ReportScreen'
import { UploadScreen } from './upload/UploadScreen'

export default function App() {
  const route = parseRoute(useHash())
  const key = route.name === 'report' ? route.id : 'upload'

  useEffect(() => {
    window.scrollTo(0, 0)
    document.title = route.name === 'report' ? 'Report · PDF Gateway' : 'PDF Gateway'
  }, [key, route.name])

  return route.name === 'report' ? <ReportScreen id={route.id} /> : <UploadScreen key="upload" />
}
