import { useState } from 'react'
import { Archive, Pencil, Plus } from 'lucide-react'
import { Empty, Modal, message } from '../../ui'
import { money } from '../orders/model'
import type { MenuCategory } from '../orders/model'
import { MenuEditor } from './MenuEditor'
import type { MenuEditorTarget } from './MenuEditor'
import { ManagementError, useManagementActions } from './officeCommands'
import type { OfficeCommands } from './officeCommands'
import { OfficeResult, useOfficeData } from './officeUI'
import { menuEditFields } from './editSnapshot'
import type { EditFields } from './editSnapshot'

type Dialog = { kind: 'editor'; target: MenuEditorTarget; original?: EditFields } |
  { kind: 'archive'; resource: MenuEditorTarget['resource']; id: number; name: string }

export function MenuManagement({ commands }: { commands: OfficeCommands }) {
  const result = useOfficeData<MenuCategory[]>('menu/')
  const actions = useManagementActions(commands, result)
  const [dialog, setDialog] = useState<Dialog>()
  const formError = commands.error || (result.error ? message(result.error) : '')

  function show(next: Dialog) {
    commands.clearError()
    if (next.kind === 'editor' && next.target.object) {
      const { resource, object } = next.target
      const original = menuEditFields(result.snapshot?.value ?? [], resource, object.id)
      if (original) setDialog({ ...next, original })
      return
    }
    setDialog(next)
  }

  function close() {
    if (commands.busy) return
    commands.clearError()
    setDialog(undefined)
  }

  async function save(fields: Record<string, unknown>) {
    if (dialog?.kind !== 'editor') return
    const { original, target: { resource, object } } = dialog
    if (object && !original) return
    const response = object && original
      ? await actions.submit(`menu/${resource}/${object.id}/`, 'PUT', { ...fields, expected: original })
      : await actions.submit(`menu/${resource}/`, 'POST', fields)
    if (response !== 'failed') setDialog(undefined)
  }

  async function archive() {
    if (dialog?.kind !== 'archive') return
    const response = await actions.submit(`menu/${dialog.resource}/${dialog.id}/`, 'DELETE')
    if (response !== 'failed') setDialog(undefined)
  }

  function rowActions(target: MenuEditorTarget, add?: { label: string; target: MenuEditorTarget }) {
    const object = target.object
    if (!object) return null
    return <div className="office-management-actions">
      {add && <button className="button" type="button" disabled={actions.disabled}
        onClick={() => show({ kind: 'editor', target: add.target })}>
        <Plus size={16} aria-hidden="true" />{add.label}
      </button>}
      <button className="button" type="button" disabled={actions.disabled} aria-label={`Изменить: ${object.name}`}
        onClick={() => show({ kind: 'editor', target })}><Pencil size={16} aria-hidden="true" />Изменить</button>
      <button className="button" type="button" disabled={actions.disabled} aria-label={`Архивировать: ${object.name}`}
        onClick={() => show({ kind: 'archive', resource: target.resource, id: object.id, name: object.name })}>
        <Archive size={16} aria-hidden="true" />В архив
      </button>
    </div>
  }

  return <>
    <div className="office-management-toolbar">
      <button type="button" className="button primary" disabled={actions.disabled}
        onClick={() => show({ kind: 'editor', target: { resource: 'categories' } })}>
        <Plus size={19} aria-hidden="true" />Добавить категорию
      </button>
    </div>
    {actions.feedback}
    {!dialog && <ManagementError error={commands.error} />}
    <OfficeResult result={result}>{categories => categories.length ? <div className="office-catalog">
      {categories.map(category => <details className="panel office-catalog-category" key={category.id}>
        <summary>{category.name}</summary>
        <div className="office-catalog-children">
          {rowActions({ resource: 'categories', object: category }, {
            label: 'Добавить блюдо', target: { resource: 'items', categoryId: category.id },
          })}
          {category.items.map(item => <details className="office-catalog-node" key={item.id}>
            <summary>{item.name}{!item.is_orderable && <small>Недоступно для заказа</small>}</summary>
            <div className="office-catalog-children">
              {rowActions({ resource: 'items', object: item, categoryId: category.id }, {
                label: 'Добавить вариант', target: { resource: 'variants', itemId: item.id },
              })}
              {item.variants.map(variant => <details className="office-catalog-node" key={variant.id}>
                <summary>{variant.name} <strong>{money(variant.price_minor)}</strong>
                  {!variant.is_orderable && <small>Недоступно для заказа</small>}</summary>
                <div className="office-catalog-children">
                  {rowActions({ resource: 'variants', object: variant, itemId: item.id }, {
                    label: 'Добавить группу', target: { resource: 'groups', variantId: variant.id },
                  })}
                  {variant.modifier_groups.map(group => <details className="office-catalog-node" key={group.id}>
                    <summary>{group.name} <small>Выбор {group.min_choices}–{group.max_choices}</small></summary>
                    <div className="office-catalog-children">
                      {rowActions({ resource: 'groups', object: group, variantId: variant.id }, {
                        label: 'Добавить модификатор', target: { resource: 'modifiers', groupId: group.id },
                      })}
                      {group.options.map(option => <div className="office-catalog-option" key={option.id}>
                        <div><strong>{option.name} · {money(option.extra_minor)}</strong>
                          <small>До {option.max_quantity}{!option.is_available && ' · На стопе'}</small></div>
                        {rowActions({ resource: 'modifiers', object: option, groupId: group.id })}
                      </div>)}
                    </div>
                  </details>)}
                </div>
              </details>)}
            </div>
          </details>)}
        </div>
      </details>)}
    </div> : <Empty>В меню пока нет категорий.</Empty>}</OfficeResult>
    {dialog?.kind === 'editor' && <MenuEditor target={dialog.target} categories={result.snapshot?.value ?? []}
      busy={commands.busy} disabled={actions.disabled} error={formError} close={close} save={fields => void save(fields)} />}
    {dialog?.kind === 'archive' && <Modal title="Архивирование" close={close}>
      <div className="office-edit-form">
        <p>Отправить в архив «{dialog.name}»? Данные оформленных заказов сохранятся.</p>
        <ManagementError error={formError} />
        <button type="button" className="button primary" disabled={actions.disabled} onClick={() => void archive()}>
          {commands.busy ? 'Отправка…' : 'Архивировать'}
        </button>
      </div>
    </Modal>}
  </>
}
