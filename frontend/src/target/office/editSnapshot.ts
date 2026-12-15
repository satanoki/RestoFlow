import type { MenuCategory } from '../orders/model'
import type { MenuEditorTarget } from './MenuEditor'

export type EditFields = Readonly<Record<string, string | number | boolean>>

export function menuEditFields(
  categories: MenuCategory[], resource: MenuEditorTarget['resource'], id: number,
): EditFields | undefined {
  for (const category of categories) {
    if (resource === 'categories' && category.id === id) return { name: category.name, sort_order: category.sort_order }
    for (const item of category.items) {
      if (resource === 'items' && item.id === id) return { name: item.name, category_id: category.id }
      for (const variant of item.variants) {
        if (resource === 'variants' && variant.id === id) return { name: variant.name, price_minor: variant.price_minor }
        for (const group of variant.modifier_groups) {
          if (resource === 'groups' && group.id === id) {
            return { name: group.name, min_choices: group.min_choices, max_choices: group.max_choices }
          }
          if (resource === 'modifiers') {
            const option = group.options.find(entry => entry.id === id)
            if (option) return { name: option.name, extra_minor: option.extra_minor, max_quantity: option.max_quantity }
          }
        }
      }
    }
  }
}
