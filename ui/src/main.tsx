import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// police embarquée par Vite, pour que la démo marche sans Internet (la police système prend le relais en cas d'échec)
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
