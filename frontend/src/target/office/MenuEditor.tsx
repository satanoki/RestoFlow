import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Failure, Modal } from '../../ui'
import { parseMinor } from '../orders/model'
import type { MenuCategory, MenuGroup, MenuItem, MenuOption, MenuVariant } from '../orders/model'
import { ManagementError } from './officeCommands'

export type MenuEditorTarget =
  | { resource: 'categories'; object?: MenuCategory }
  | { resource: 'items'; object?: MenuItem; categoryId: number }
  | { resource: 'variants'; object?: MenuVariant; itemId: number }
  | { resource: 'groups'; object?: MenuGroup; variantId: number }
  | { resource: 'modifiers'; object?: MenuOption; groupId: number }

export const menuTitles: Record<MenuEditorTarget['resource'], string> = {
  categories: 'Категория', items: 'Блюдо', variants: 'Вариант', groups: 'Группа модификаторов', modifiers: 'Модификатор',
}

function minorInput(value = 0) {
  const minor = BigInt(value)
  return `${minor / 100n},${String(minor % 100n).padStart(2, '0')}`
}

function MinorField({ name, label, value }: { name: string; label: string; value?: number }) {
  return <label>{label}<input name={name} inputMode="decimal" required defaultValue={minorInput(value)} /></label>
}

function NumberField({ name, label, value, min = 0, max = 32767 }: {
  name: string; label: string; value: number; min?: number; max?: number
}) {
  return <label>{label}<input name={name} type="number" step={1} min={min} max={max} required defaultValue={value} /></label>
}

function OptionFields({ suffix, option }: { suffix: string; option?: MenuOption }) {
  return <>
    <MinorField name={`extra_minor${suffix}`} label="Доплата, ₽" value={option?.extra_minor} />
    <NumberField name={`max_quantity${suffix}`} label="Макс. количество" min={1} value={option?.max_quantity ?? 1} />
  </>
}

export function MenuEditor({ target, categories, busy, disabled, error, close, save }: {
  target: MenuEditorTarget; categories: MenuCategory[]; busy: boolean; disabled: boolean; error: string
  close: () => void; save: (fields: Record<string, unknown>) => void
}) {
  const [optionRows, setOptionRows] = useState<number[]>([])
  const nextRow = useRef(1)
  const [validation, setValidation] = useState('')
  const creating = !target.object

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (disabled) return
    const data = new FormData(event.currentTarget)
    const text = (field: string) => String(data.get(field) ?? '').trim()
    const number = (field: string) => Number(text(field))
    const minor = (field: string) => parseMinor(text(field))
    const name = text('name')
    if (!name) return setValidation('Введите название.')
    let fields: Record<string, unknown> = { name }
    const moneyError = 'Укажите сумму в рублях с точностью до двух знаков после запятой.'

    switch (target.resource) {
      case 'categories':
        fields.sort_order = number('sort_order')
        break
      case 'items': {
        fields.category_id = number('category_id')
        if (creating) {
          const price_minor = minor('price_minor')
          const variantName = text('variant_name')
          if (!variantName) return setValidation('Введите название первого варианта.')
          if (price_minor === undefined) return setValidation(moneyError)
          fields.variant = { name: variantName, price_minor }
        }
        break
      }
      case 'variants': {
        const price_minor = minor('price_minor')
        if (price_minor === undefined) return setValidation(moneyError)
        fields.price_minor = price_minor
        if (creating) fields.item_id = target.itemId
        break
      }
      case 'groups': {
        const min_choices = number('min_choices')
        const max_choices = number('max_choices')
        if (min_choices > max_choices) return setValidation('Минимум превышает максимум.')
        fields = { ...fields, min_choices, max_choices }
        if (creating) {
          const options = optionRows.map(row => ({
            name: text(`option_name_${row}`), extra_minor: minor(`extra_minor_${row}`),
            max_quantity: number(`max_quantity_${row}`),
          }))
          if (options.some(option => !option.name)) return setValidation('Введите названия модификаторов.')
          if (options.some(option => option.extra_minor === undefined)) return setValidation(moneyError)
          if (min_choices > options.length) return setValidation('Добавьте модификаторы для минимального выбора.')
          fields = { ...fields, variant_id: target.variantId, options }
        }
        break
      }
      case 'modifiers': {
        const extra_minor = minor('extra_minor')
        if (extra_minor === undefined) return setValidation(moneyError)
        fields = { ...fields, extra_minor, max_quantity: number('max_quantity') }
        if (creating) fields.group_id = target.groupId
        break
      }
    }
    setValidation('')
    save(fields)
  }

  return <Modal title={`${menuTitles[target.resource]} · ${creating ? 'создание' : 'редактирование'}`} close={close}>
    <form className="office-edit-form" onSubmit={submit}>
      <label>Название<input name="name" required maxLength={target.resource === 'items' ? 160 : 100}
        defaultValue={target.object?.name} /></label>
      {target.resource === 'categories' && <NumberField name="sort_order" label="Порядок" max={2147483647}
        value={target.object?.sort_order ?? 0} />}
      {target.resource === 'items' && <>
        <label>Категория<select name="category_id" defaultValue={target.categoryId}>
          {categories.map(category => <option key={category.id} value={category.id}>{category.name}</option>)}
        </select></label>
        {creating && <>
          <label>Первый вариант<input name="variant_name" required maxLength={100} defaultValue="Стандартный" /></label>
          <MinorField name="price_minor" label="Цена, ₽" />
        </>}
      </>}
      {target.resource === 'variants' && <MinorField name="price_minor" label="Цена, ₽" value={target.object?.price_minor} />}
      {target.resource === 'groups' && <>
        <NumberField name="min_choices" label="Минимум разных модификаторов" value={target.object?.min_choices ?? 0} />
        <NumberField name="max_choices" label="Максимум разных модификаторов" value={target.object?.max_choices ?? 1} />
        {creating && <>
          {optionRows.map((row, index) => <fieldset key={row}>
            <legend>Модификатор {index + 1}</legend>
            <label>Название<input name={`option_name_${row}`} required maxLength={100} /></label>
            <OptionFields suffix={`_${row}`} />
            <button type="button" className="button" disabled={busy}
              onClick={() => setOptionRows(rows => rows.filter(id => id !== row))}>Убрать из формы</button>
          </fieldset>)}
          <button type="button" className="button" disabled={busy} onClick={() => {
            const row = nextRow.current++
            setOptionRows(rows => [...rows, row])
          }}>Добавить модификатор</button>
        </>}
      </>}
      {target.resource === 'modifiers' && <OptionFields suffix="" option={target.object} />}
      {validation ? <Failure text={validation} /> : <ManagementError error={error} />}
      <button type="submit" className="button primary" disabled={disabled}>{busy ? 'Отправка…' : 'Сохранить'}</button>
    </form>
  </Modal>
}
