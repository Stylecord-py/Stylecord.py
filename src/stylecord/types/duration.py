from datetime import datetime as dt
from datetime import timedelta

EPOCH = dt(1970, 1, 1)

class Duration(float):
    def __new__(
        cls, 
        timestamp:str | int | float = None,
        datetime:dt = None,
        *, 
        weeks:int | float = 0, 
        days:int | float = 0,
        hours:int | float = 0,
        minutes:int | float = 0,
        seconds:int | float = 0,
        milliseconds:int | float = 0,
        microseconds:int | float = 0,
        **kwargs
    ):
        has_timestamp = timestamp is not None
        has_datetime = datetime is not None
        has_kwargs = any([weeks, days, hours, minutes, seconds, milliseconds, microseconds]) or bool(kwargs)

        if (has_timestamp + has_datetime + has_kwargs) > 1:
            raise ValueError(
                "Initialization conflict: provide only ONE option "
                "(timestamp, datetime, or time arguments like hours, days, etc.)"
            )
        
        if timestamp is not None:
            td = timedelta(seconds=float(timestamp))

        elif datetime is not None:
            td = datetime - EPOCH
        
        else:
            td = timedelta(
                weeks=weeks,
                days=days,
                hours=hours,
                minutes=minutes,
                seconds=seconds,
                milliseconds=milliseconds,
                microseconds=microseconds,
                **kwargs
            )

        total_seconds_float = td.total_seconds()
        obj = super().__new__(cls, total_seconds_float)
        obj._td = td
        
        total_micros = int(td.microseconds + td.seconds * 1_000_000 + td.days * 86400 * 1_000_000)
        obj._is_negative = total_micros < 0
        abs_micros = abs(total_micros)
        
        total_secs = abs_micros // 1_000_000
        micros_remainder = abs_micros % 1_000_000
        
        obj.weeks, rem = divmod(total_secs, 60 * 60 * 24 * 7)
        obj.days, rem = divmod(rem, 60 * 60 * 24)
        obj.hours, rem = divmod(rem, 60 * 60)
        obj.minutes, obj.seconds = divmod(rem, 60)
        
        obj.milliseconds = micros_remainder // 1000
        obj.microseconds = micros_remainder % 1000

        obj.timestamp = total_seconds_float
        obj.datetime = EPOCH + td

        return obj

    #===| math operations |===#
    def __add__(self, other):
        return Duration(super().__add__(float(other)))
    
    def __radd__(self, other):
        return Duration(float(other) + float(self))

    def __sub__(self, other):
        return Duration(super().__sub__(float(other)))
    
    def __rsub__(self, other):
        return Duration(float(other) - float(self))

    def __mul__(self, other):
        return Duration(super().__mul__(float(other)))
    
    def __rmul__(self, other):
        return Duration(float(other) * float(self))

    def __truediv__(self, other):
        return Duration(super().__truediv__(float(other)))

    def __rtruediv__(self, other):
        return Duration(float(other) / float(self))

    def __floordiv__(self, other):
        return Duration(super().__floordiv__(float(other)))

    def __rfloordiv__(self, other):
        return Duration(float(other) // float(self))

    def __mod__(self, other):
        return Duration(super().__mod__(float(other)))

    def __rmod__(self, other):
        return Duration(float(other) % float(self))

    def __pow__(self, other):
        return Duration(super().__pow__(float(other)))

    def __rpow__(self, other):
        return Duration(float(other) ** float(self))

    def __neg__(self):
        return Duration(-float(self))

    def __pos__(self):
        return self

    def __abs__(self):
        return Duration(abs(float(self)))
        
    #===| funcs |===#
    def __int__(self) -> int:
        return int(self.timestamp)

    def __float__(self) -> float:
        return self.timestamp

    def __str__(self) -> str:
        prefix = "-" if getattr(self, '_is_negative', False) else ""
        return (
            f"{prefix}{self.weeks}w {self.days}d "
            f"{self.hours}h {self.minutes}m {self.seconds}s "
            f"{self.milliseconds}ms {self.microseconds}μs"
        )

    def __repr__(self):
        return (
            f"<{self.__class__.__name__} "
            f"str='{str(self)}' "
            f"timestamp={self.timestamp} "
            f"datetime={self.datetime}>"
        )