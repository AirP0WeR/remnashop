from app.modules.saved_methods.dto import SavedMethodDto


def same_card(left: SavedMethodDto, right: SavedMethodDto) -> bool:
    """One card saved by two payments; without a number there is nothing to tell by."""
    return left.id == right.id or (
        left.last4 is not None
        and (left.shop_id, left.kind, left.last4, left.expiry_month, left.expiry_year)
        == (right.shop_id, right.kind, right.last4, right.expiry_month, right.expiry_year)
    )
