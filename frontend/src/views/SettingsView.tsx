import BootstrapPanel from '../components/auth/BootstrapPanel'
import InvitePanel from '../components/auth/InvitePanel'
import OfficerSignIn from '../components/auth/OfficerSignIn'
import Diagnostics from '../components/Diagnostics'
import { ViewHeader } from '../components/ui'

/** Authentication lives here and is never prompted on startup. */
export default function SettingsView() {
  return (
    <div className="view" data-testid="settings-view">
      <ViewHeader page="settings" />
      <div className="split">
        <div className="stack">
          <OfficerSignIn />
          <BootstrapPanel />
        </div>
        <div className="stack">
          <InvitePanel />
        </div>
      </div>
      <Diagnostics />
    </div>
  )
}
