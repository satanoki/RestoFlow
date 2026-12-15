import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Failure, Loading, message } from '../../ui'
import { CatalogResults, CatalogSearch, useCatalogSearch } from '../orders/Catalog'
import type { MenuCategory, MenuItem } from '../orders/model'

export function WaiterOrder({ panel, categories, loaded, error, refresh, disabled, select }: {
  panel: (footer: HTMLElement | null) => ReactNode; categories: MenuCategory[];
  loaded: boolean; error: unknown; refresh: () => void; disabled: boolean; select: (item: MenuItem) => void;
}) {
  const search = useCatalogSearch()
  const [footer, setFooter] = useState<HTMLDivElement | null>(null)
  const scroll = useRef<HTMLDivElement>(null)
  const results = useRef<HTMLElement>(null)

  function showResults() {
    const container = scroll.current
    const section = results.current
    if (container && section) container.scrollTop += section.getBoundingClientRect().top - container.getBoundingClientRect().top
  }

  useEffect(() => {
    if (!search.search && scroll.current) scroll.current.scrollTop = 0
  }, [search.search])

  return <div className="waiter-order">
    <CatalogSearch state={search} onSubmit={showResults} />
    <div className="waiter-order-scroll" ref={scroll}>
      {panel(footer)}
      <section className="panel waiter-results" ref={results} aria-label="Результаты поиска и меню">
        <h2>{search.search ? 'Результаты поиска' : 'Меню'}</h2>
        {!!error && <Failure text={message(error)} retry={refresh} />}
        {loaded ? <CatalogResults state={search} categories={categories} select={select} disabled={disabled} />
          : !error && <Loading />}
      </section>
    </div>
    <div className="waiter-actions panel" ref={setFooter} />
  </div>
}
