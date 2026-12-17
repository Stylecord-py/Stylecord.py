from dataclasses import dataclass

@dataclass(frozen=True)
class LibraryInfo:
    name: str = "Stylecord.py"
    version: str = "1.0.0.beta-2"
    organization: str = "Stylecord-py"
    website_url: str = "https://stylecord.netlify.app"

    @property
    def repository_url(self) -> str:
        return f"https://www.github.com/{self.organization}/{self.name}"

    @property
    def url(self) -> str:
        return self.website_url or repository_url
    
    @property
    def user_agent(self) -> str:
        return f"{self.name} ({self.url} {self.version})"