import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// font bundled by Vite, so the demo works without internet (the system font takes over if it fails)
import '@fontsource-variable/inter'
import './styles.css'
import App from './App.tsx'
import { applyTheme } from './lib/theme'

applyTheme()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
