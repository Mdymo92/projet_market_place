/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Kong gateway, http://localhost:8000 by default */
  readonly VITE_API_URL?: string
}
