from ..types.snowflake import Snowflake

def create_navegation_id(name:str, suffix:str = None) -> str:
    end = f":{suffix}" if suffix else None
    return f"<id:{name}{end}>"

class GuildNavigation:
    customize = create_navegation_id("customize")
    browse = create_navegation_id("browse")
    guide = create_navegation_id("guide")
    linked_roles = create_navegation_id("linked-roles")

    @staticmethod
    def linked_role_id(role_id:Snowflake) -> str:
        base = create_navegation_id("linked_roles", suffix=role_id.value)
        return base