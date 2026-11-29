"""Test-only translation of the project's .pyx files into plain Python.

It is NOT the Cython compiler. It keeps the semantics that matter for logic tests:
cdef classes have no __dict__ (undeclared attributes fail), C attributes start with
their C defaults, typed arguments/attributes are checked, cdef locals become plain
assignments. Cython compile errors (closures in cpdef, cimport paths, signature
compatibility, ...) can NOT be found this way.
"""
import ast
import importlib.abc
import importlib.util
import inspect
import numbers
import pathlib
import re
import sys

PY_TYPES = ("object", "str", "dict", "list", "tuple", "bytes", "bool", "set")
INT_TYPES = ("long long", "unsigned int", "int", "long", "size_t", "Py_ssize_t")
FLOAT_TYPES = ("double", "float")
TYPE_WORDS = "|".join(re.escape(t) for t in INT_TYPES + FLOAT_TYPES + ("bint",) + PY_TYPES)
TYPE_WORDS = TYPE_WORDS.replace("long\\ long", "long\\ long")

FUNC_RE = re.compile(rf"^(?P<indent>\s*)(?P<kw>async\s+def|def|cpdef|cdef)\s+(?:(?:{TYPE_WORDS})\s+)*(?P<name>[A-Za-z_]\w*)\s*\(")
CLASS_RE = re.compile(r"^(?P<indent>\s*)cdef\s+class\s+(?P<name>\w+)\s*(?:\((?P<bases>[^)]*)\))?\s*:\s*$")
ATTR_RE = re.compile(rf"^(?P<indent>\s+)cdef\s+(?:public|readonly)\s+(?P<type>{TYPE_WORDS})\s+(?P<name>\w+)\s*$")
LOCAL_RE = re.compile(rf"^(?P<indent>\s*)cdef\s+(?P<type>{TYPE_WORDS})\s+(?P<rest>.+)$")

PATCH_HOOK = None


def default_for(typ):
    if typ in FLOAT_TYPES:
        return "0.0"
    if typ in INT_TYPES:
        return "0"
    if typ == "bint":
        return "False"
    return "None"


def split_top(text, sep=","):
    parts, depth, cur, quote = [], 0, [], None
    for ch in text:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            cur.append(ch)
        elif ch in "([{":
            depth += 1
            cur.append(ch)
        elif ch in ")]}":
            depth -= 1
            cur.append(ch)
        elif ch == sep and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def balance(text):
    depth, quote = 0, None
    for ch in text:
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
    return depth


def parse_signature(text):
    start = text.index("(")
    depth, end = 0, None
    for i in range(start, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                end = i
                break
    params, tail = text[start + 1:end], text[end + 1:]
    names, types, out = [], {}, []
    for raw in split_top(params):
        raw = raw.strip()
        if not raw:
            continue
        if raw.startswith("*") or raw == "/" or ":" in raw.split("=")[0]:
            out.append(raw)
            continue
        left, _, default = raw.partition("=")
        tokens = left.split()
        name, typ = tokens[-1], " ".join(tokens[:-1]) or None
        if typ:
            types[name] = typ
        out.append(f"{name}={default.strip()}" if default.strip() else name)
        names.append(name)
    return ", ".join(out), tail, types


def translate(source):
    lines = source.split("\n")
    n = len(lines)
    out, class_stack, table, i = [], [], {}, 0

    def class_attrs(start, indent):
        found, j = [], start + 1
        while j < n:
            line = lines[j]
            if line.strip() and (len(line) - len(line.lstrip())) <= indent:
                break
            m = ATTR_RE.match(line)
            if m:
                found.append((m.group("name"), m.group("type")))
            j += 1
        return found

    while i < n:
        line = lines[i]
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())

        while class_stack and stripped and indent <= class_stack[-1][1]:
            class_stack.pop()

        m = CLASS_RE.match(line)
        if m:
            name, bases = m.group("name"), m.group("bases")
            attrs = class_attrs(i, indent)
            pad = " " * (indent + 4)
            header = f"{m.group('indent')}class {name}({bases or ''}):"
            out.append(f"{header} #@{i + 1}")
            out.append(f"{pad}__slots__ = ({''.join(repr(a) + ', ' for a, _ in attrs)})")
            out.append(f"{pad}__cy_attrs__ = {{{', '.join(repr(a) + ': ' + repr(t) for a, t in attrs)}}}")
            out.append(f"{pad}def __new__(cls, *args, **kwargs):")
            out.append(f"{pad}    self = super().__new__(cls)")
            for a, t in attrs:
                out.append(f"{pad}    object.__setattr__(self, {a!r}, {default_for(t)})")
            out.append(f"{pad}    return self")
            if attrs:
                out.append(f"{pad}def __setattr__(self, name, value):")
                out.append(f"{pad}    object.__setattr__(self, name, __cy_coerce__(type(self), name, value))")
            class_stack.append((name, indent))
            i += 1
            continue

        m = ATTR_RE.match(line)
        if m:
            out.append(f"{m.group('indent')}pass #@{i + 1} cdef attr")
            i += 1
            continue

        m = FUNC_RE.match(line)
        if m:
            chunk, j = line, i
            while balance(chunk) > 0 and j + 1 < n:
                j += 1
                chunk += " " + lines[j].strip()
            params, tail, types = parse_signature(chunk[chunk.index(m.group("name")):])
            kw = "async def" if m.group("kw").startswith("async") else "def"
            out.append(f"{m.group('indent')}{kw} {m.group('name')}({params}){tail.rstrip()} #@{i + 1}")
            out.extend([f"{m.group('indent')}#@{k + 1} (sig cont.)" for k in range(i + 1, j + 1)])
            if types:
                owner = class_stack[-1][0] if class_stack and indent == class_stack[-1][1] + 4 else ("" if indent == 0 else None)
                if owner is not None:
                    table[f"{owner}.{m.group('name')}" if owner else m.group("name")] = types
            i = j + 1
            continue

        m = LOCAL_RE.match(line)
        if m and "(" not in m.group("rest").split("=")[0]:
            typ, rest = m.group("type"), m.group("rest")
            stmts = []
            if balance(rest) > 0:
                out.append(f"{m.group('indent')}{rest.strip()} #@{i + 1}")
                i += 1
                continue
            for decl in split_top(rest):
                decl = decl.strip()
                if "=" in decl:
                    stmts.append(decl)
                elif decl:
                    stmts.append(f"{decl} = {default_for(typ)}")
            out.append(f"{m.group('indent')}{'; '.join(stmts) or 'pass'} #@{i + 1}")
            i += 1
            continue

        out.append(f"{line} #@{i + 1}" if stripped and not stripped.startswith("#") and not line.rstrip().endswith(('"""', "'''")) and "\"\"\"" not in line else line)
        i += 1

    out.append(f"__cy_register__(globals(), {table!r})")
    return "\n".join(out)


def check_type(typ, value):
    if typ == "object":
        return True
    if typ in INT_TYPES:
        return not isinstance(value, (float, str, bytes)) and hasattr(value, "__index__")
    if typ in FLOAT_TYPES:
        return isinstance(value, numbers.Real)
    if typ == "bint":
        return True
    if value is None:
        return True
    return isinstance(value, {"str": str, "dict": dict, "list": list, "tuple": tuple, "bytes": bytes, "bool": bool, "set": set}[typ])


def cy_coerce(cls, name, value):
    for klass in cls.__mro__:
        typ = klass.__dict__.get("__cy_attrs__", {}).get(name)
        if typ:
            if not check_type(typ, value):
                raise TypeError(f"Cannot assign {type(value).__name__} to attribute '{name}' of type {typ}")
            return float(value) if typ in FLOAT_TYPES else value
    return value


def cy_register(ns, table):
    for qual, types in table.items():
        owner, _, fname = qual.rpartition(".")
        holder = ns[owner] if owner else None
        raw = holder.__dict__[fname] if holder else ns[fname]
        if isinstance(raw, (classmethod, staticmethod, property)):
            continue
        sig = inspect.signature(raw)

        def make(raw=raw, sig=sig, types=types, qual=qual):
            def wrapper(*args, **kwargs):
                bound = sig.bind(*args, **kwargs)
                for name, typ in types.items():
                    if name in bound.arguments and not check_type(typ, bound.arguments[name]):
                        raise TypeError(f"Argument '{name}' has incorrect type (expected {typ}, got {type(bound.arguments[name]).__name__}) in {qual}()")
                return raw(*args, **kwargs)

            wrapper.__name__, wrapper.__qualname__, wrapper.__doc__ = raw.__name__, raw.__qualname__, raw.__doc__
            if inspect.iscoroutinefunction(raw):
                inspect.markcoroutinefunction(wrapper)
            return wrapper

        if holder:
            setattr(holder, fname, make())
        else:
            ns[fname] = make()


class PyxLoader(importlib.abc.Loader):
    def __init__(self, path):
        self.path = pathlib.Path(path)

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        source = self.path.read_text(encoding="utf-8")
        if PATCH_HOOK is not None:
            source = PATCH_HOOK(self.path.as_posix(), source)
        module.__dict__["__cy_register__"] = cy_register
        module.__dict__["__cy_coerce__"] = cy_coerce
        text = translate(source)
        lines = text.split("\n")
        origin, last = [1], 1
        for line in lines:
            found = re.search(r"#@(\d+)", line)
            last = int(found.group(1)) if found else last
            origin.append(last)
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if hasattr(node, "lineno"):
                node.lineno = origin[node.lineno]
                node.end_lineno = origin[node.end_lineno]
        exec(compile(tree, str(self.path), "exec"), module.__dict__)


class PyxFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if not path:
            return None
        last = fullname.rpartition(".")[2]
        for base in path:
            candidate = pathlib.Path(base) / f"{last}.pyx"
            if candidate.exists() and not (pathlib.Path(base) / f"{last}.py").exists():
                return importlib.util.spec_from_loader(fullname, PyxLoader(candidate), origin=str(candidate))
        return None


def install():
    if not any(isinstance(f, PyxFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, PyxFinder())

