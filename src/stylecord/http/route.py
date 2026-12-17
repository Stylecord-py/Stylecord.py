from dataclasses import dataclass, field


MAJOR_PARAMS = ("channel_id", "guild_id", "webhook_id")


@dataclass(slots=True)
class Route:
    method: str
    path: str
    parameters: dict[str, str | int] = field(init=False, default_factory=dict)

    def __init__(self, method: str, path: str, **parameters: str | int) -> None:
        self.method = method.upper()
        self.path = path
        self.parameters = parameters

    @property
    def url(self) -> str:
        formatted_path = self.path.format(**self.parameters)
        return f"https://discord.com/api/v10{formatted_path}"

    @property
    def bucket_key(self) -> str:
        major = ":".join(
            f"{key}={self.parameters[key]}"
            for key in MAJOR_PARAMS
            if key in self.parameters
        )
        return f"{self.method}:{self.path}:{major}"
