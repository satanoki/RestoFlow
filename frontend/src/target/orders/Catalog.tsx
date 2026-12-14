import { Keyboard, Search, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Empty, Failure, Loading, message } from '../../ui'
import { read } from '../api'
import { usePolling } from '../usePolling'
import { money } from './model'
import type { MenuCategory, MenuItem } from './model'

export function MenuCards({ categories, select, disabled }: {
  categories: MenuCategory[]; select: (item: MenuItem) => void; disabled: boolean;
}) {
  if (!categories.some(category => category.items.length)) return <Empty>Блюда не найдены.</Empty>
  return <div className="menu-groups">
    {categories.filter(category => category.items.length > 0).map(category => <section key={category.id}>
      <h3>{category.name}</h3>
      <div className="menu-grid">
        {category.items.map(item => {
          const orderable = item.variants.filter(variant => variant.is_orderable)
          const variants = orderable.length ? orderable : item.variants
          const prices = variants.map(variant => variant.price_minor)
          return <button type="button" className="menu-card" key={item.id} onClick={() => select(item)}
            disabled={disabled || !item.is_orderable}>
            <strong>{item.name}</strong>
            <span>{prices.length > 0 && `${Math.min(...prices) !== Math.max(...prices) ? 'от ' : ''}${money(Math.min(...prices))}`}
              {!item.is_orderable && <span className="stop-tag">Стоп</span>}</span>
          </button>
        })}
      </div>
    </section>)}
  </div>
}

function SearchResults({ query, select, disabled }: {
  query: string; select: (item: MenuItem) => void; disabled: boolean;
}) {
  const load = useCallback((signal: AbortSignal) =>
    read<MenuCategory[]>(`menu/?q=${encodeURIComponent(query)}`, signal), [query])
  const menu = usePolling(load)
  return <>
    {menu.error ? <Failure text={message(menu.error)} retry={menu.refresh} /> : null}
    {menu.snapshot ? <MenuCards categories={menu.snapshot.value} select={select} disabled={disabled || !menu.fresh} />
      : !menu.error && <Loading />}
  </>
}

const keyboardRows = {
  ru: ['1234567890-', 'йцукенгшщзхъ', 'фывапролджэ', 'ячсмитьбюё.'],
  en: ['1234567890-', 'qwertyuiop[]', "asdfghjkl;'", '`zxcvbnm,.'],
}

export function Catalog({ categories, select, disabled }: {
  categories: MenuCategory[]; select: (item: MenuItem) => void; disabled: boolean;
}) {
  const [query, setQuery] = useState('')
  const [debounced, setDebounced] = useState('')
  const [category, setCategory] = useState<number | null>(null)
  const [keyboard, setKeyboard] = useState(false)
  const [language, setLanguage] = useState<'ru' | 'en'>('ru')
  const scroll = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const search = query.trim()

  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(search), 220)
    return () => window.clearTimeout(timer)
  }, [search])

  useEffect(() => { scroll.current?.scrollTo(0, 0) }, [category, debounced])

  function type(key: string) {
    const field = input.current
    const start = field?.selectionStart ?? query.length
    const end = field?.selectionEnd ?? start
    const from = key === 'Backspace' && start === end ? Math.max(0, start - 1) : start
    const inserted = key === 'Backspace' ? '' : key
    const next = (query.slice(0, from) + inserted + query.slice(end)).slice(0, 160)
    setQuery(next)
    requestAnimationFrame(() => field?.setSelectionRange(from + inserted.length, from + inserted.length))
  }

  const shown = category === null ? categories : categories.filter(item => item.id === category)
  return <section className="panel order-region catalog-region" aria-label="Меню">
    <div className="region-head">
      <h2>Меню</h2>
      <div className="catalog-search">
        <Search size={19} aria-hidden="true" />
        <input ref={input} type="text" value={query} maxLength={160} placeholder="Поиск по всему меню"
          aria-label="Поиск по всему меню" onChange={event => setQuery(event.target.value)} />
        {query && <button className="button icon-action" type="button" onClick={() => setQuery('')}
          aria-label="Очистить поиск"><X size={19} aria-hidden="true" /></button>}
        <button className="button icon-action" type="button" aria-label="Экранная клавиатура"
          aria-expanded={keyboard} onClick={() => setKeyboard(value => !value)}><Keyboard size={20} aria-hidden="true" /></button>
      </div>
      {!search && <div className="category-list" role="group" aria-label="Категории меню">
        <button type="button" className="button" aria-pressed={category === null} onClick={() => setCategory(null)}>Все</button>
        {categories.map(group => <button type="button" key={group.id} className="button"
          aria-pressed={category === group.id} onClick={() => setCategory(group.id)}>{group.name}</button>)}
      </div>}
    </div>
    <div className="region-scroll catalog-scroll" ref={scroll}>
      {search ? search === debounced ? <SearchResults query={debounced} select={select} disabled={disabled} /> : <Loading />
        : <MenuCards categories={shown} select={select} disabled={disabled} />}
    </div>
    {keyboard && <div className="search-keyboard" role="group" aria-label="Клавиши поиска">
      {keyboardRows[language].map(row => <div key={row}>
        {[...row].map(char => <button type="button" className="button" key={char}
          onMouseDown={event => event.preventDefault()} onClick={() => type(char)}>{char}</button>)}
      </div>)}
      <div>
        <button type="button" className="button" onClick={() => setLanguage(value => value === 'ru' ? 'en' : 'ru')}>
          {language === 'ru' ? 'EN' : 'РУС'}
        </button>
        <button type="button" className="button space-key" onMouseDown={event => event.preventDefault()}
          onClick={() => type(' ')}>Пробел</button>
        <button type="button" className="button" onMouseDown={event => event.preventDefault()}
          onClick={() => type('Backspace')}>Стереть</button>
      </div>
    </div>}
  </section>
}
