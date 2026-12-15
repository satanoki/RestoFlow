import { Ban, Check } from 'lucide-react'
import { Empty } from '../../ui'

type Availability = { id: number; name: string; is_available: boolean }
type Variant = Availability & { modifier_groups: { id: number; name: string; options: Availability[] }[] }
type Item = Availability & { variants: Variant[] }
export type KitchenCategory = { id: number; name: string; items: Item[] }
export type StopResource = 'items' | 'variants' | 'modifiers'

export function KitchenStopList({ categories, disabled, change }: {
  categories: KitchenCategory[]
  disabled: boolean
  change: (resource: StopResource, id: number, available: boolean) => void
}) {
  function row(resource: StopResource, object: Availability) {
    const available = object.is_available
    const Icon = available ? Ban : Check
    const action = available ? 'На стоп' : 'Снять со стопа'
    return <div className="kitchen-stop-row">
      <span>{object.name}</span>
      {!available && <strong className="kitchen-stop-status">На стопе</strong>}
      <button type="button" className="button" disabled={disabled} aria-label={`${action}: ${object.name}`}
        onClick={() => change(resource, object.id, !available)}>
        <Icon size={17} aria-hidden="true" />{action}
      </button>
    </div>
  }

  if (!categories.some(category => category.items.length)) return <Empty>В меню пока нет позиций.</Empty>
  return <div className="kitchen-stop-list">
    {categories.filter(category => category.items.length).map(category =>
      <section className="panel kitchen-stop-category" key={category.id}>
        <h2>{category.name}</h2>
        {category.items.map(item => <div className="kitchen-stop-item" key={item.id}>
          {row('items', item)}
          {item.variants.length > 0 && <details>
            <summary>Варианты и модификаторы</summary>
            {item.variants.map(variant => <div className="kitchen-stop-variant" key={variant.id}>
              {row('variants', variant)}
              {variant.modifier_groups.map(group => <section key={group.id} className="kitchen-stop-group">
                <h3>{group.name}</h3>
                {group.options.map(option => <div key={option.id}>{row('modifiers', option)}</div>)}
              </section>)}
            </div>)}
          </details>}
        </div>)}
      </section>)}
  </div>
}
