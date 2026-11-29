from datetime import datetime

from enum import Enum

from ..types.duration import Duration

class DiscordTimestampStyles(Enum):
    short_time:str = "t"; t:str = "t" # 16:20
    medium_time:str = "T"; T:str = "T" # 16:20:30
    short_date:str = "d"; d:str = "d" # 20/04/2021
    long_date:str = "D"; D:str = "D" # April 20, 2021
    long_date_short_time:str = "f"; f:str = "f" # April 20, 2021 at 16:20
    full_data_short_time:str = "F"; F:str = "F" # Tuesday, April 20, 2021 at 16:20
    short_date_short_time:str = "s"; s:str = "s" # 20/04/2021, 16:20
    short_date_medium_time:str = "S"; S:str = "S" # 20/04/2021, 16:20:30
    relative_time:str = "R"; R = "R" # 4 years ago

class DiscordTimestamp:
    @staticmethod
    def format(timestamp:Duration | datetime | int | float | str, style:str = 'f') -> str:
        if isinstance(timestamp, datetime):
            epoch = int(timestamp.timestamp())
        else:
            epoch = int(timestamp)
        
        return f"<t:{epoch}:{getattr(DiscordTimestampStyles, style, 'f')}>"