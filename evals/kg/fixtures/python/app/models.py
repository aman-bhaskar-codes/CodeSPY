class Base:
    def describe(self):
        return "base"


class Owner(Base):
    def __init__(self, name):
        self.name = name

    def label(self):
        return self.name.title()


def build_owner(name):
    return Owner(name)
