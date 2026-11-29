def command(name=None, aliases=None, prefix=None, prefixes=None):
    def decorator(func):
        func.__stylecord_command__ = {
            "name": name or func.__name__,
            "aliases": aliases or [],
            "prefixes": prefixes or []
        }
        if prefix is not None and prefix not in func.__stylecord_command__["prefixes"]:
            func.__stylecord_command__["prefixes"].append(prefix)
        
        return func
    return decorator

def listener(event_name=None):
    def decorator(func):
        func.__stylecord_listener__ = event_name or func.__name__
        return func
    return decorator