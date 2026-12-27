import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'
import { ThemeProvider } from './components/ThemeToggle.jsx'
import { registerServiceWorker } from './utils/pwa.js'
import { initMotionPreference } from './utils/motionPreference.js'
import './styles/pwa.css'
import './styles/paper.css'

initMotionPreference()
registerServiceWorker()

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ThemeProvider>
      <App />
    </ThemeProvider>
  </StrictMode>,
)
