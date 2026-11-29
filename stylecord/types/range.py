class Range:
    def __init__(self, min_value:float, max_value:float, scale:int = None):
        self.min_value = min_value
        self.max_value = max_value
        self.scale = scale

    def __call__(self, value:int | float) -> int | float:
        if not isinstance(value, (int, float)):
            raise TypeError(f"The value had to be 'int or float'.")

        if not (self.min_value <= value <= self.max_value):
            raise ValueError(f"The value had to be between: {self.min_value}, {self.max_value}")

        if self.scale is not None:
            parts = str(float(value)).split(".")
            decimal_places = len(parts[1]) if len(parts) > 1 else 0
            if decimal_places > self.scale:
                raise ValueError(f"The number of decimal places in the value is greater than: {self.scale}")

        return value

    def __contains__(self) -> bool:
        try:
            return self.min_value <= value <= self.max_value
        except TypeError:
            return False

    def __repr__(self):
        return f"Range(min={self.min_value}, max={self.max_value}, scale={self.scale})"