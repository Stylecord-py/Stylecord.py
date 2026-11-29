import inspect

def auto_slots(cls):
    temporary_instance = cls.__new__(cls)
    
    detected_variables = set()
    original_setattr = temporary_instance.__setattr__
    
    def mock_setattr(name, value):
        detected_variables.add(name)
    
    temporary_instance.__setattr__ = mock_setattr

    try:
        sig = inspect.signature(cls.__init__)
        fake_arguments = [None] * (len(sig.parameters) - 1)
        cls.__init__(temporary_instance, *fake_arguments)
    except Exception:
        class DictFake(dict):
            def __getitem__(self, key): return DictFake()
            def get(self, key, default=None): return DictFake()
        
        try:
            cls.__init__(temporary_instance, DictFake())
        except Exception:
            pass
            
    temporary_instance.__setattr__ = original_setattr

    if not detected_variables:
        return cls

    namespace = dict(cls.__dict__)
    namespace['__slots__'] = tuple(detected_variables)
    
    for f in detected_variables:
        namespace.pop(f, None)
    namespace.pop('__dict__', None)
    namespace.pop('__weakref__', None)
    
    return type(cls.__name__, cls.__bases__, namespace)