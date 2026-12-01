from app.models import Owner, build_owner


def register(name):
    owner = build_owner(name)
    return owner


async def refresh(owner: Owner):
    return owner.label()
