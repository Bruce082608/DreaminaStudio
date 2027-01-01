import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'
import { ThemeProvider } from './components/ThemeToggle.jsx'
import { registerServiceWorker } from './utils/pwa.js'
import { desktopGetServerConfig, isRealDesktopHost } from './utils/desktopBridge.js'
import { bindDesktopSession } from './utils/desktopSession'
import { initMotionPreference } from './utils/motionPreference.js'
import './styles/pwa.css'
import './styles/paper.css'

initMotionPreference()
registerServiceWorker()

const root = createRoot(document.getElementById('root'))

async function start() {
  if (isRealDesktopHost()) {
    try {
      // The native startup script may still describe the previous server after reload.
      bindDesktopSession(await desktopGetServerConfig())
    } catch {
      root.render(<main role="alert">
        <p>未能确认当前服务器。为保护账号，已暂停登录。</p>
        <button type="button" onClick={() => window.location.reload()}>重新加载</button>
      </main>)
      return
    }
  }
  root.render(
    <StrictMode>
      <ThemeProvider>
        <App />
      </ThemeProvider>
    </StrictMode>,
  )
}

void start()
