from ..types.color import Color

class ColorsMeta(type):
    def __getattr__(cls, name:str) -> Color:
        try:
            return cls._themes[name.lower()]
        except KeyError:
            raise AttributeError(
                f"{cls.__name__} has no theme {name!r}"
            ) from None

class Colors(metaclass=ColorsMeta):
    _themes: dict[str, Color] = {
        "blue": Color(0x0000FF),
        "red": Color(0xFF0000),
        "orange": Color(0xFF7F00),
        "yellow": Color(0xFFFF00),
        "green": Color(0x00FF00),
        "indigo": Color(0x4B0082),
        "violet": Color(0x8B00FF),
        "pink": Color(0xFFC0CB),
        "gold": Color(0xFFD700),
        "black": Color(0x000000),
        "white": Color(0xFFFFFF),
        "gray": Color(0x808080),
        "grey": Color(0x808080),
    }

    @classmethod
    def add_theme(cls, name:str, color:Color):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Theme name cannot be empty.")

        if not isinstance(color, Color):
            raise TypeError("color must be a Color instance.")

        name = name.strip().lower()

        if not name.isidentifier():
            raise ValueError("Invalid theme name.")

        #if name in self._themes:
        #    raise ValueError(f"Theme {name!r} already exists.")

        cls._themes[name] = color