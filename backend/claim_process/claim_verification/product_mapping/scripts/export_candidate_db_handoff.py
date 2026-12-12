"""Export DB evidence for ALL retrieved products, without identity-status gating.

Matched means retrieved DB candidates, not verified product identity.
Every candidate carries its own type-specific DB; competing products are never
merged into one fictitious formulation. Original claim fields are preserved.
"""


def source_ids(row):
    found={p['product_id'] for p in row.get('candidates',[])}
    selected=row.get('selected_product')
    if selected:found.add(selected['product_id'])
    found.update(row.get('selected_group_product_ids',[]))
    return sorted(found)

