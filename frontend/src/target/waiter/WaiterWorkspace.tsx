import { useLayoutEffect, useState } from 'react'
import type { Session } from '../api'
import { OrderWorkspace } from '../orders/OrderWorkspace'
import './waiter.css'

export function WaiterWorkspace({ session }: { session: Session }) {
  const [compact, setCompact] = useState(false)

  useLayoutEffect(() => {
    const viewport = window.visualViewport
    const style = document.documentElement.style
    function update() {
      if (viewport && viewport.scale !== 1) return
      const height = viewport?.height ?? window.innerHeight
      setCompact(height < 360)
      style.setProperty('--waiter-viewport-height', `${height}px`)
      style.setProperty('--waiter-viewport-top', `${viewport?.offsetTop ?? 0}px`)
    }
    update()
    window.addEventListener('resize', update)
    viewport?.addEventListener('resize', update)
    viewport?.addEventListener('scroll', update)
    return () => {
      window.removeEventListener('resize', update)
      viewport?.removeEventListener('resize', update)
      viewport?.removeEventListener('scroll', update)
      style.removeProperty('--waiter-viewport-height')
      style.removeProperty('--waiter-viewport-top')
    }
  }, [])

  return <OrderWorkspace session={session} compactFooter={compact} />
}
