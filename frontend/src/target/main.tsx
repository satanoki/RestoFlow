import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { TargetApp } from './TargetApp'
import './target.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {location.protocol === 'https:' ? <TargetApp /> : <main className="entry">
      <div className="panel login-panel" role="alert">Откройте целевой клиент по HTTPS.</div>
    </main>}
  </StrictMode>,
)
