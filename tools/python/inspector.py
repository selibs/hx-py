import os
import sys, json, ast
import re


STD_HAXE_TYPES = {
    "_thread": "python.lib.ThreadLowLevel",
    "builtins": "python.lib.Builtins",
    "codecs": "python.lib.Codecs",
    "codecs.Codec": "python.lib.codecs.Codec",
    "codecs.StreamReader": "python.lib.codecs.StreamReader",
    "codecs.StreamReaderWriter": "python.lib.codecs.StreamReaderWriter",
    "codecs.StreamWriter": "python.lib.codecs.StreamWriter",
    "dataclasses.Any": "Any",
    "datetime.datetime": "python.lib.datetime.Datetime",
    "datetime.timedelta": "python.lib.datetime.Timedelta",
    "datetime.timezone": "python.lib.datetime.Timezone",
    "datetime.tzinfo": "python.lib.datetime.Tzinfo",
    "io.BlockingIOError": "python.lib.io.BlockingIOError",
    "io.BufferedIOBase": "python.lib.io.BufferedIOBase",
    "io.BufferedRandom": "python.lib.io.BufferedRandom",
    "io.BufferedReader": "python.lib.io.BufferedReader",
    "io.BufferedRWPair": "python.lib.io.BufferedRWPair",
    "io.BufferedWriter": "python.lib.io.BufferedWriter",
    "io.BytesIO": "python.lib.io.BytesIO",
    "io.FileIO": "python.lib.io.FileIO",
    "io.IOBase": "python.lib.io.IOBase",
    "io.RawIOBase": "python.lib.io.RawIOBase",
    "io.StringIO": "python.lib.io.StringIO",
    "io.TextIOBase": "python.lib.io.TextIOBase",
    "io.TextIOWrapper": "python.lib.io.TextIOWrapper",
    "io.UnsupportedOperation": "python.lib.io.UnsupportedOperation",
    "collections.deque": "sys.thread.NativeDeque",
    "functools": "python.lib.Functools",
    "glob": "python.lib.Glob",
    "hashlib": "python.lib.Hashlib",
    "inspect": "python.lib.Inspect",
    "io": "python.lib.Io",
    "json.JSONDecoder": "python.lib.json.JSONDecoder",
    "json.JSONEncoder": "python.lib.json.JSONEncoder",
    "json": "python.lib.Json",
    "math": "Math",
    "msvcrt": "python.lib.Msvcrt",
    "os": "python.lib.Os",
    "os.path": "python.lib.os.Path",
    "pprint": "python.lib.Pprint",
    "random": "python.lib.Random",
    "re": "python.lib.Re",
    "select": "python.lib.Select",
    "shutil": "python.lib.Shutil",
    "socket": "python.lib.Socket",
    "socket.socket": "python.lib.socket.Socket",
    "ssl.Purpose": "python.lib.ssl.Purpose",
    "ssl.SSLContext": "python.lib.ssl.SSLContext",
    "ssl.SSLSession": "python.lib.ssl.SSLSession",
    "ssl.SSLSocket": "python.lib.ssl.SSLSocket",
    "subprocess.Popen": "python.lib.subprocess.Popen",
    "subprocess": "python.lib.Subprocess",
    "sys": "python.lib.Sys",
    "tempfile": "python.lib.Tempfile",
    "termios": "python.lib.Termios",
    "threading.Condition": "python.lib.threading.Condition",
    "threading.Lock": "python.lib.threading.Lock",
    "threading.RLock": "python.lib.threading.RLock",
    "threading.Semaphore": "python.lib.threading.Semaphore",
    "threading.Thread": "python.lib.threading.Thread",
    "threading.local": "sys.thread.Tls",
    "time": "python.lib.Time",
    "time.struct_time": "python.lib.time.StructTime",
    "timeit": "python.lib.Timeit",
    "traceback": "python.lib.Traceback",
    "tty": "python.lib.Tty",
    "urllib.parse": "python.lib.urllib.Parse",
    "xml.etree.ElementTree": "python.lib.xml.etree.ElementTree",
    "xml.etree.ElementTree.Element": "python.lib.xml.etree.Element",
}

MODULE_EXPORTS_CACHE = {}
MODULE_IMPORTS_CACHE = {}
SOURCE_AST_CACHE = {}
MODULE_ANALYSIS_CACHE = {}
PARSED_MODULE_CACHE = {}
MODULE_SOURCE_CACHE = {}
MODULE_STUBS = {}
STUB_TYPE_NAMES = {}
STUB_CLASSES_BY_HAXE_NAME = {}
INSPECTED_MODULES = set()
BASE_CLASS_CACHE = {}
BASE_CLASS_LOADING = set()
EFFECTIVE_CLASS_MEMBERS = {}
SELF_ASSIGN_RE = re.compile(r"\bself\s*\.\s*[^\W\d]\w*\s*(?::|=)")


TYPING_TYPE_NAMES = {
    "Any",
    "Callable",
    "ClassVar",
    "Dict",
    "Iterable",
    "Iterator",
    "List",
    "Literal",
    "Mapping",
    "Optional",
    "Sequence",
    "Set",
    "Tuple",
    "Type",
    "Union",
}


def type_ref(name: str, params=None):
    result = {"name": name}
    if params:
        result["params"] = params
    return result


def anonymous_type(fields=None):
    return {"fields": [] if fields is None else fields}


def haxe_string_expr(value: str):
    return json.dumps(value)


def meta_ref(name: str, params=None):
    return {"name": name, "params": [] if params is None else params}


def string_meta(name: str, *params: str):
    return meta_ref(name, [haxe_string_expr(param) for param in params])


def pos_ref(path: str, min_pos: int, max_pos: int):
    return {"min": min_pos, "max": max_pos, "file": os.path.abspath(path)}


class SourceMap:
    def __init__(self, path: str, source: str):
        self.path = os.path.abspath(path)
        self.source_lines = source.splitlines(keepends=True)
        self.lines = [line.encode("utf-8") for line in self.source_lines]
        self.line_offsets = []

        offset = 0
        for line in self.lines:
            self.line_offsets.append(offset)
            offset += len(line)

    def node_pos(self, node):
        if not hasattr(node, "lineno"):
            return {"min": 0, "max": 0, "file": self.path}

        start = self.line_offsets[node.lineno - 1] + node.col_offset
        end_lineno = getattr(node, "end_lineno", node.lineno)
        end_col_offset = getattr(node, "end_col_offset", node.col_offset)
        end = self.line_offsets[end_lineno - 1] + end_col_offset
        return {"min": start, "max": end, "file": self.path}

    def name_pos(self, node, name: str, last: bool = False):
        if not hasattr(node, "lineno"):
            return pos_ref(self.path, 0, 0)

        line = self.lines[node.lineno - 1]
        name_bytes = name.encode("utf-8")
        start_col = node.col_offset
        end_lineno = getattr(node, "end_lineno", node.lineno)
        end_col = getattr(node, "end_col_offset", len(line)) if end_lineno == node.lineno else len(line)
        segment = line[start_col:end_col]
        index = segment.rfind(name_bytes) if last else segment.find(name_bytes)

        if index == -1:
            return self.node_pos(node)

        start = self.line_offsets[node.lineno - 1] + start_col + index
        return {"min": start, "max": start + len(name_bytes), "file": self.path}

    def node_source(self, node):
        return "".join(self.source_lines[node.lineno - 1:getattr(node, "end_lineno", node.lineno)])


def load_source_ast(path: str):
    path = os.path.abspath(path)
    stat = os.stat(path)
    cache_key = (stat.st_mtime_ns, stat.st_size)
    cached = SOURCE_AST_CACHE.get(path)
    if cached is not None and cached[0] == cache_key:
        return cached[1]

    with open(path, "r", encoding="utf-8", newline="") as file:
        source = file.read()
    result = (source, ast.parse(source, filename=path), SourceMap(path, source))
    SOURCE_AST_CACHE[path] = (cache_key, result)
    return result


BUILTIN_TYPES = {
    "Any": type_ref("Any"),
    "any": type_ref("Any"),
    "object": type_ref("Dynamic"),
    "int": type_ref("Int"),
    "float": type_ref("Float"),
    "bool": type_ref("Bool"),
    "str": type_ref("String"),
    "bytes": type_ref("python.Bytes"),
    "bytearray": type_ref("python.Bytearray"),
    "list": type_ref("Array", [type_ref("Dynamic")]),
    "set": type_ref("python.Set", [type_ref("Dynamic")]),
    "dict": type_ref("python.Dict", [type_ref("Dynamic"), type_ref("Dynamic")]),
    "tuple": type_ref("python.Tuple", [type_ref("Dynamic")]),
    "None": type_ref("Void"),
}


def default_type(t):
    return t if t is not None else type_ref("Dynamic")


def dynamic_type():
    return type_ref("Dynamic")


def node_pos(context, node):
    source_map = context.get("source_map") if context else None
    if source_map is None:
        return pos_ref("", 0, 0)
    return source_map.node_pos(node)


def node_name_pos(context, node, name: str, last: bool = False):
    source_map = context.get("source_map") if context else None
    if source_map is None:
        return pos_ref("", 0, 0)
    return source_map.name_pos(node, name, last)


def to_haxe_module_part(name: str):
    if not name:
        return name
    if name.startswith("_"):
        return "P" + name
    return name[:1].upper() + name[1:]


def to_haxe_type_part(name: str):
    if not name:
        return name
    return "P" + name if name.startswith("_") else name


def to_haxe_module_name(module_name: str):
    if not module_name:
        return module_name

    parts = module_name.split(".")
    parts[:-1] = [part.lower() for part in parts[:-1]]
    parts[-1] = to_haxe_module_part(parts[-1])
    return ".".join(parts)


def haxe_module_parts(module_name: str):
    parts = to_haxe_module_name(module_name).split(".")
    return parts[:-1], parts[-1]


def haxe_class_path(haxe_module_name: str, class_name: str):
    module_type = haxe_module_name.rsplit(".", 1)[-1]
    class_parts = [to_haxe_type_part(part) for part in class_name.split(".")]

    if len(class_parts) == 1 and class_parts[0] == module_type:
        return haxe_module_name

    haxe_class_name = "_".join(class_parts)
    return f"{haxe_module_name}.{haxe_class_name}" if haxe_module_name else haxe_class_name


def haxe_external_class_path(full_name: str, root_package: str):
    if not root_package or not full_name.startswith(root_package + "."):
        return full_name

    parts = full_name.split(".")
    if len(parts) < 3:
        return full_name

    class_name = parts[-1]
    haxe_module_name = to_haxe_module_name(".".join(parts[:-1]))
    return haxe_class_path(haxe_module_name, class_name)


def external_haxe_class_path(module_name: str, object_path: str):
    return haxe_class_path(to_haxe_module_name(module_name), object_path)


def python_module_import_meta(module_name: str):
    if "." not in module_name:
        return string_meta(":pythonImport", module_name)

    module_package, module_part = module_name.rsplit(".", 1)
    return string_meta(":pythonImport", module_package, module_part)


def python_object_import_meta(module_name: str, object_path: str):
    if "." in object_path:
        return string_meta(":pythonImport", module_name)
    return string_meta(":pythonImport", module_name, object_path)


def module_definition_meta(module_name: str):
    module_part = module_name.rsplit(".", 1)[-1]
    return [
        string_meta(":native", module_part),
        python_module_import_meta(module_name)
    ]


def object_definition_meta(module_name: str, object_path: str):
    return [
        string_meta(":native", object_path),
        python_object_import_meta(module_name, object_path)
    ]


def split_imported_type(origin, rest: str):
    module_name = origin["module"]
    imported_object = origin.get("object")

    if imported_object:
        object_path = imported_object + (f".{rest}" if rest else "")
        return module_name, object_path

    if not rest:
        return None, None

    parts = rest.split(".")
    object_index = next(
        (i for i, part in enumerate(parts) if part[:1].isupper() or part.startswith("_")),
        len(parts) - 1
    )
    if object_index > 0:
        module_name += "." + ".".join(parts[:object_index])
    return module_name, ".".join(parts[object_index:])


def register_external_stub(context, module_name: str, object_path: str, position=None):
    module = MODULE_STUBS.get(module_name)
    if module is None:
        module_pack, module_part = haxe_module_parts(module_name)
        source = find_module_source(
            module_name,
            context["source_map"].path,
            context["python_module_name"]
        )
        file = os.path.abspath(source or context["source_map"].path)
        module = {
            "name": module_part,
            "pack": module_pack,
            "file": file,
            "meta": module_definition_meta(module_name),
            "vars": [],
            "funcs": [],
            "enums": [],
            "aliases": [],
            "classes": []
        }
        MODULE_STUBS[module_name] = module
        STUB_TYPE_NAMES[module_name] = set()
    else:
        file = module["file"]

    def add_stub(object_name, class_name, class_position):
        type_names = STUB_TYPE_NAMES[module_name]
        if class_name in type_names:
            return
        cls = make_synthetic_class(
            class_name,
            class_position,
            object_definition_meta(module_name, object_name)
        )
        module["classes"].append(cls)
        type_names.add(class_name)
        STUB_CLASSES_BY_HAXE_NAME[
            external_haxe_class_path(module_name, object_name)
        ] = cls

    class_name = "_".join(to_haxe_type_part(part) for part in object_path.split("."))
    add_stub(object_path, class_name, position or pos_ref(file, 0, 0))
    if module_name not in INSPECTED_MODULES:
        context["inspection_session"]["stub_modules"].add(module_name)


def mark_external_stub_interface(type_value):
    if not isinstance(type_value, dict) or not type_value.get("name"):
        return
    cls = STUB_CLASSES_BY_HAXE_NAME.get(type_value["name"])
    if cls is not None:
        cls["isInterface"] = True


def register_external_type(context, module_name: str, object_path: str, position=None):
    resolved = inspect_imported_type(context, module_name, object_path)
    if resolved is None:
        resolved = (module_name, object_path)
    resolved_module, resolved_object = resolved
    qualified_name = f"{resolved_module}.{resolved_object}"
    typing_type = resolve_typing_name(qualified_name)
    if typing_type is not None:
        return typing_type
    std_haxe_type = STD_HAXE_TYPES.get(qualified_name)
    if std_haxe_type is not None:
        return type_ref(std_haxe_type)
    register_external_stub(
        context,
        resolved_module,
        resolved_object,
        position
    )
    return type_ref(external_haxe_class_path(resolved_module, resolved_object))


def resolve_typing_name(name: str):
    if not name.startswith("typing."):
        return None

    short_name = name.rsplit(".", 1)[-1]
    if short_name == "Any":
        return type_ref("Any")
    if short_name in TYPING_TYPE_NAMES:
        return type_ref(short_name)
    return None


def _resolve_type_name(name: str, context, position=None):
    if not name:
        return name

    std_haxe_types = STD_HAXE_TYPES

    if name in BUILTIN_TYPES:
        return BUILTIN_TYPES[name]

    if name in std_haxe_types:
        return type_ref(std_haxe_types[name])

    if context is None:
        return type_ref(name)

    type_params = context.get("type_params", {})
    if name in type_params:
        return type_ref(type_params[name])

    aliases = context["aliases"]
    imports = context["imports"]
    import_origins = context["import_origins"]
    root_package = context["root_package"]
    local_types = context.get("local_types", context["local_classes"])
    haxe_module_name = context["haxe_module_name"]

    first, _, rest = name.partition(".")

    if name in aliases:
        return type_ref(haxe_class_path(haxe_module_name, name))

    if first in imports:
        full_name = imports[first] + (f".{rest}" if rest else "")
        typing_name = resolve_typing_name(full_name)
        if typing_name is not None:
            return typing_name
        if full_name in std_haxe_types:
            return type_ref(std_haxe_types[full_name])
        origin = import_origins[first]
        module_name, object_path = split_imported_type(origin, rest)
        if root_package and full_name.startswith(root_package + "."):
            if module_name and object_path:
                resolved = inspect_imported_type(context, module_name, object_path)
                if resolved is not None:
                    module_name, object_path = resolved
                qualified_name = f"{module_name}.{object_path}"
                typing_type = resolve_typing_name(qualified_name)
                if typing_type is not None:
                    return typing_type
                std_haxe_type = std_haxe_types.get(qualified_name)
                if std_haxe_type is not None:
                    return type_ref(std_haxe_type)
                register_external_stub(
                    context,
                    module_name,
                    object_path,
                    position
                )
                return type_ref(external_haxe_class_path(module_name, object_path))
            return type_ref(haxe_external_class_path(full_name, root_package))
        if module_name and object_path:
            definition_pos = origin.get("pos") if origin.get("object") and not rest else position
            return register_external_type(context, module_name, object_path, definition_pos or origin.get("pos"))
        return dynamic_type()

    typing_name = resolve_typing_name(name)
    if typing_name is not None:
        return typing_name

    if name in local_types or first in local_types:
        return type_ref(haxe_class_path(haxe_module_name, name))

    return type_ref(haxe_external_class_path(name, root_package))


def resolve_type_name(name: str, context, position=None):
    if context is None or "_type_cache" not in context:
        return _resolve_type_name(name, context, position)

    key = (name, tuple(context.get("type_params", {}).items()))
    cache = context["_type_cache"]
    if key not in cache:
        cache[key] = _resolve_type_name(name, context, position)
    return cache[key]


def ast_name(n):
    if isinstance(n, ast.Name):
        return n.id
    if isinstance(n, ast.Attribute):
        parent = ast_name(n.value)
        return f"{parent}.{n.attr}" if parent else n.attr
    if isinstance(n, ast.Constant):
        if n.value is None:
            return "None"
        if isinstance(n.value, str):
            return n.value
        if n.value is Ellipsis:
            return "..."
    if isinstance(n, ast.List):
        return ", ".join(filter(None, (ast_name(e) for e in n.elts)))
    return ast.unparse(n)


def collect_type_names(nodes):
    names = set()

    def visit(node):
        if node is None:
            return
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                visit(ast.parse(node.value, mode="eval").body)
            except SyntaxError:
                pass
            return
        if isinstance(node, ast.Name):
            names.add(node.id)
            return
        for child in ast.iter_child_nodes(node):
            visit(child)

    for node in nodes:
        visit(node)
    return names


def type_var_call_kind(node):
    if not isinstance(node, ast.Call):
        return None
    name = ast_name(node.func).rsplit(".", 1)[-1]
    return name if name in ("TypeVar", "ParamSpec", "TypeVarTuple") else None


def type_var_spec(name, node):
    kind = type_var_call_kind(node)
    if kind is None:
        return None

    constraints = list(node.args[1:]) if kind == "TypeVar" else []
    bound = None
    default = None
    for keyword in node.keywords:
        if keyword.arg == "bound":
            bound = keyword.value
        elif keyword.arg == "default":
            default = keyword.value

    return {
        "name": name,
        "kind": kind,
        "constraints": constraints,
        "bound": bound,
        "default": default
    }


def collect_type_vars(tree):
    result = {}
    for node in tree.body:
        target = None
        value = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target = node.targets[0]
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target = node.target
            value = node.value

        if target is not None:
            spec = type_var_spec(target.id, value)
            if spec is not None:
                result[target.id] = spec
    return result


def declared_type_param_specs(node):
    specs = []
    for param in getattr(node, "type_params", []):
        kind = type(param).__name__
        name = param.name
        bound = getattr(param, "bound", None)
        constraints = []
        if isinstance(bound, ast.Tuple):
            constraints = list(bound.elts)
            bound = None
        specs.append({
            "name": name,
            "kind": kind,
            "constraints": constraints,
            "bound": bound,
            "default": getattr(param, "default_value", None)
        })
    return specs


def referenced_type_var_specs(nodes, context, excluded=None):
    excluded = set() if excluded is None else set(excluded)
    names = collect_type_names(nodes)
    return [
        spec for name, spec in context.get("type_vars", {}).items()
        if name in names and name not in excluded
    ]


def union_type_refs(types):
    if not types:
        return None
    result = types[-1]
    for item in reversed(types[:-1]):
        result = type_ref("haxe.extern.EitherType", [item, result])
    return result


def scoped_type_params(specs, context):
    unique_specs = []
    seen = set()
    for spec in specs:
        if spec["name"] not in seen:
            unique_specs.append(spec)
            seen.add(spec["name"])

    scoped_context = dict(context)
    names = dict(context.get("type_params", {}))
    names.update({spec["name"]: to_haxe_type_part(spec["name"]) for spec in unique_specs})
    scoped_context["type_params"] = names

    params = []
    for spec in unique_specs:
        param = {"name": names[spec["name"]]}
        if spec.get("bound") is not None:
            param["constraints"] = [default_type(map_ast_type(spec["bound"], scoped_context))]
        elif spec.get("constraints"):
            constraints = [default_type(map_ast_type(item, scoped_context)) for item in spec["constraints"]]
            param["constraints"] = [union_type_refs(constraints)]
        if spec.get("default") is not None:
            param["defaultType"] = default_type(map_ast_type(spec["default"], scoped_context))
        params.append(param)

    return params, scoped_context


def map_ast_type(t, context=None):
    def split_subscript_args(n):
        if isinstance(n, ast.Tuple):
            return list(n.elts)
        return [n]

    def map_union(nodes):
        if len(nodes) < 2:
            raise Exception("Invalid number of union types!")

        result = map_ast_type(nodes[-1], context)
        for node in reversed(nodes[:-1]):
            result = type_ref("haxe.extern.EitherType", [map_ast_type(node, context), result])
        return result

    def dynamic():
        return type_ref("Dynamic")

    if t is None:
        return None

    if isinstance(t, ast.BinOp) and isinstance(t.op, ast.BitOr):
        parts = []

        def collect_union(node):
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
                collect_union(node.left)
                collect_union(node.right)
            else:
                parts.append(node)

        collect_union(t)
        return map_union(parts)

    if isinstance(t, ast.Constant):
        if t.value is None:
            return type_ref("Void")
        if isinstance(t.value, str):
            try:
                return map_ast_type(ast.parse(t.value, mode="eval").body, context)
            except SyntaxError:
                return type_ref(t.value)

    if isinstance(t, ast.Name):
        return resolve_type_name(t.id, context, node_name_pos(context, t, t.id))

    if isinstance(t, ast.Attribute):
        return resolve_type_name(ast_name(t), context, node_name_pos(context, t, t.attr, True))

    if isinstance(t, ast.Subscript):
        raw_name = ast_name(t.value)
        short_name = raw_name.rsplit(".", 1)[-1]
        args = split_subscript_args(t.slice)

        if short_name in ("List", "list"):
            return type_ref("Array", [dynamic() if len(args) == 0 else map_ast_type(args[0], context)])

        if short_name in ("Set", "set"):
            return type_ref("python.Set", [dynamic() if len(args) == 0 else map_ast_type(args[0], context)])

        if short_name in ("Dict", "dict"):
            mapped = [map_ast_type(a, context) for a in args]
            while len(mapped) < 2:
                mapped.append(dynamic())
            return type_ref("python.Dict", mapped[:2])

        if short_name in ("Tuple", "tuple"):
            mapped = [map_ast_type(a, context) for a in args]
            if len(mapped) == 0:
                return type_ref("python.Tuple", [dynamic()])
            if len(mapped) == 2 and ast_name(args[1]) == "...":
                return type_ref("python.Tuple", [mapped[0]])
            if len(mapped) > 5:
                return type_ref("python.Tuple", [dynamic()])
            return type_ref(f"python.Tuple.Tuple{len(mapped)}", mapped)

        if short_name == "ClassVar":
            return dynamic() if len(args) == 0 else map_ast_type(args[0], context)

        if short_name == "Type":
            return type_ref("Class", [dynamic() if len(args) == 0 else map_ast_type(args[0], context)])

        if short_name == "Callable":
            return type_ref("haxe.Constraints.Function")

        if short_name in ("Iterable", "Sequence"):
            return type_ref("python.NativeIterable", [dynamic() if len(args) == 0 else map_ast_type(args[0], context)])

        if short_name == "Iterator":
            return type_ref("python.NativeIterator", [dynamic() if len(args) == 0 else map_ast_type(args[0], context)])

        if short_name == "Mapping":
            mapped = [map_ast_type(a, context) for a in args]
            while len(mapped) < 2:
                mapped.append(dynamic())
            return type_ref("python.Dict", mapped[:2])

        if short_name == "Union":
            return map_union(args)

        if short_name == "Optional":
            return map_union(args + [ast.Constant(value=None)])

        if short_name == "Literal":
            literal_types = []
            for arg in args:
                if isinstance(arg, ast.Constant):
                    if arg.value is None:
                        literal_type = type_ref("Void")
                    else:
                        literal_type = map_ast_type(ast.Name(id=type(arg.value).__name__), context)
                    if literal_type not in literal_types:
                        literal_types.append(literal_type)
                else:
                    dyn = dynamic()
                    if dyn not in literal_types:
                        literal_types.append(dyn)

            if not literal_types:
                return dynamic()
            if len(literal_types) == 1:
                return literal_types[0]
            result = literal_types[-1]
            for literal_type in reversed(literal_types[:-1]):
                result = type_ref("haxe.extern.EitherType", [literal_type, result])
            return result

        raw_part = raw_name.rsplit(".", 1)[-1]
        resolved = resolve_type_name(raw_name, context, node_name_pos(context, t.value, raw_part, True))
        mapped = [map_ast_type(a, context) for a in args]
        return type_ref(resolved["name"], mapped if mapped else [dynamic()])

    raw_name = ast.unparse(t)
    return resolve_type_name(raw_name, context, node_name_pos(context, t, raw_name.rsplit(".", 1)[-1], True))


def parse_arg(arg, has_default: bool, context=None, wrapper: str = None):
    arg_type = default_type(map_ast_type(arg.annotation, context))
    if wrapper is not None:
        arg_type = type_ref(wrapper, [arg_type])

    result = {
        "name": arg.arg,
        "type": arg_type
    }
    if has_default:
        result["opt"] = True
    return result


def parse_keyword_field(arg, has_default: bool, context=None):
    field = {
        "name": arg.arg,
        "pos": node_name_pos(context, arg, arg.arg, True),
        "type": default_type(map_ast_type(arg.annotation, context)),
        "getter": "default",
        "setter": "default"
    }
    if has_default:
        field["meta"] = [meta_ref(":optional")]
    return field


def parse_func(name: str, obj, skip_first_arg: bool = False, is_static: bool = None, context=None):
    signature_nodes = [
        *(arg.annotation for arg in obj.args.posonlyargs + obj.args.args + obj.args.kwonlyargs),
        obj.args.vararg.annotation if obj.args.vararg is not None else None,
        obj.args.kwarg.annotation if obj.args.kwarg is not None else None,
        obj.returns
    ]
    declared_specs = declared_type_param_specs(obj)
    declared_names = {spec["name"] for spec in declared_specs}
    active_names = set(context.get("type_params", {})) if context else set()
    legacy_specs = referenced_type_var_specs(signature_nodes, context or {}, active_names | declared_names)
    params, function_context = scoped_type_params(declared_specs + legacy_specs, context or {})
    args = []

    positional = obj.args.posonlyargs + obj.args.args
    defaults = [False] * (len(positional) - len(obj.args.defaults))
    defaults += [True] * len(obj.args.defaults)

    if skip_first_arg and positional:
        positional = positional[1:]
        defaults = defaults[1:]

    for arg, has_default in zip(positional, defaults):
        args.append(parse_arg(arg, has_default, function_context))

    if obj.args.vararg is not None:
        args.append(parse_arg(obj.args.vararg, True, function_context, "python.VarArgs"))

    if obj.args.kwonlyargs or obj.args.kwarg is not None:
        keyword_fields = [
            parse_keyword_field(arg, default is not None, function_context)
            for arg, default in zip(obj.args.kwonlyargs, obj.args.kw_defaults)
        ]
        keyword_name = obj.args.kwarg.arg if obj.args.kwarg is not None else "kwargs"
        used_names = {arg["name"] for arg in args}
        while keyword_name in used_names:
            keyword_name = f"_{keyword_name}"
        keyword_arg = {
            "name": keyword_name,
            "type": type_ref("python.KwArgs", [anonymous_type(keyword_fields)])
        }
        if all(default is not None for default in obj.args.kw_defaults):
            keyword_arg["opt"] = True
        args.append(keyword_arg)

    func = {
        "name": name,
        "pos": node_name_pos(context, obj, name),
        "args": args,
        "type": default_type(map_ast_type(obj.returns, function_context))
    }

    if params:
        func["params"] = params

    if is_static:
        func["isStatic"] = True

    return func


def decorator_name(decorator):
    if isinstance(decorator, ast.Call):
        decorator = decorator.func
    if isinstance(decorator, ast.Name):
        return decorator.id
    if isinstance(decorator, ast.Attribute):
        parent = decorator_name(decorator.value)
        return f"{parent}.{decorator.attr}" if parent else decorator.attr
    return ast.unparse(decorator)


def has_decorator(node, names):
    return any(decorator_name(d).rsplit(".", 1)[-1] in names for d in node.decorator_list)


def is_overload(node):
    return has_decorator(node, {"overload"})


def is_property(node):
    return has_decorator(node, {"property"})


def is_property_setter(node):
    return has_decorator(node, {"setter"})


def is_property_deleter(node):
    return has_decorator(node, {"deleter"})


def property_setter_type(node):
    positional = node.args.posonlyargs + node.args.args
    return positional[-1].annotation if len(positional) > 1 else None


def parse_var(
    name: str,
    type_node=None,
    is_static: bool = None,
    context=None,
    name_node=None,
    getter: str = "default",
    setter: str = "default"
):
    var = {
        "name": name,
        "pos": node_name_pos(context, name_node, name, True) if name_node is not None else node_pos(context, type_node),
        "type": default_type(map_ast_type(type_node, context)),
        "getter": getter,
        "setter": setter
    }

    if is_static:
        var["isStatic"] = True

    return var


def add_var(vars, var, accessors_authoritative=False):
    for existing in vars:
        if existing["name"] == var["name"] and existing.get("isStatic") == var.get("isStatic"):
            if accessors_authoritative:
                existing["getter"] = var["getter"]
                existing["setter"] = var["setter"]

                existing["pos"] = var["pos"]
                if var["type"] != type_ref("Dynamic"):
                    existing["type"] = var["type"]

            if existing["type"] == type_ref("Dynamic") and var["type"] != type_ref("Dynamic"):
                existing["type"] = var["type"]
            return
    vars.append(var)


def parse_assign_targets(target):
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        names = []
        for item in target.elts:
            names.extend(parse_assign_targets(item))
        return names
    return []


def parse_assign_target_nodes(target):
    if isinstance(target, ast.Name):
        return [(target.id, target)]
    if isinstance(target, (ast.Tuple, ast.List)):
        names = []
        for item in target.elts:
            names.extend(parse_assign_target_nodes(item))
        return names
    return []


def parse_string_list(node):
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        items = []
        for item in node.elts:
            if not isinstance(item, ast.Constant) or not isinstance(item.value, str):
                return None
            items.append(item.value)
        return items
    return None


def collect_public_names(tree):
    public_names = None

    for node in tree.body:
        if isinstance(node, ast.Assign):
            if not any(isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets):
                continue
            names = parse_string_list(node.value)
            if names is not None:
                public_names = set(names)
            continue

        if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id == "__all__":
            names = parse_string_list(node.value)
            if names is not None:
                if public_names is None:
                    public_names = set()
                public_names.update(names)

    return public_names


def is_public_name(name: str, public_names):
    if name.startswith("_"):
        return True
    if public_names is not None:
        return name in public_names
    return True


def is_type_alias_annotation(annotation):
    if annotation is None:
        return False
    return ast_name(annotation).rsplit(".", 1)[-1] == "TypeAlias"


def is_type_expr(node, context):
    if node is None:
        return False

    if isinstance(node, ast.Constant):
        if node.value is None:
            return True
        if isinstance(node.value, str):
            try:
                return is_type_expr(ast.parse(node.value, mode="eval").body, context)
            except SyntaxError:
                return False
        return False

    if isinstance(node, ast.Name):
        name = node.id
        return (
            name in BUILTIN_TYPES
            or name in context["imports"]
            or name in context["local_classes"]
            or name in context["aliases"]
            or name in context.get("type_vars", {})
            or name in context.get("type_params", {})
            or name in TYPING_TYPE_NAMES
        )

    if isinstance(node, ast.Attribute):
        first = ast_name(node).split(".", 1)[0]
        return first in context["imports"] or ast_name(node) in STD_HAXE_TYPES

    if isinstance(node, ast.Subscript):
        raw_name = ast_name(node.value)
        short_name = raw_name.rsplit(".", 1)[-1]
        return short_name in TYPING_TYPE_NAMES or is_type_expr(node.value, context)

    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return is_type_expr(node.left, context) and is_type_expr(node.right, context)

    return False


def collect_aliases(tree, context, public_names):
    aliases = {}
    alias_positions = {}
    alias_params = {}

    for node in tree.body:
        if isinstance(node, getattr(ast, "TypeAlias", ())):
            if not isinstance(node.name, ast.Name) or not is_public_name(node.name.id, public_names):
                continue
            name = node.name.id
            specs = declared_type_param_specs(node)
            params, alias_context = scoped_type_params(specs, context)
            aliases[name] = default_type(map_ast_type(node.value, alias_context))
            alias_positions[name] = node_name_pos(context, node.name, name)
            if params:
                alias_params[name] = params
            continue

        if isinstance(node, ast.AnnAssign):
            if not isinstance(node.target, ast.Name):
                continue
            name = node.target.id
            if not is_public_name(name, public_names):
                continue
            if is_type_alias_annotation(node.annotation) and node.value is not None:
                specs = referenced_type_var_specs([node.value], context)
                params, alias_context = scoped_type_params(specs, context)
                aliases[name] = default_type(map_ast_type(node.value, alias_context))
                alias_positions[name] = node_name_pos(context, node.target, name)
                if params:
                    alias_params[name] = params
            continue

        if isinstance(node, ast.Assign):
            targets = []
            for target in node.targets:
                targets.extend(parse_assign_target_nodes(target))
            if len(targets) != 1:
                continue

            name, target_node = targets[0]
            if not is_public_name(name, public_names):
                continue
            if is_type_expr(node.value, context):
                specs = referenced_type_var_specs([node.value], context)
                params, alias_context = scoped_type_params(specs, context)
                aliases[name] = default_type(map_ast_type(node.value, alias_context))
                alias_positions[name] = node_name_pos(context, target_node, name)
                if params:
                    alias_params[name] = params

    return aliases, alias_positions, alias_params


def parse_class_var_target(target):
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self":
        return target.attr
    return None


def parse_instance_var_target(target):
    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self":
        return target.attr
    return None


def parse_self_assigns(func, context):
    if not SELF_ASSIGN_RE.search(context["source_map"].node_source(func)):
        return []

    vars = []

    for node in ast.walk(func):
        if isinstance(node, ast.AnnAssign):
            name = parse_instance_var_target(node.target)
            if name is not None:
                add_var(vars, parse_var(name, node.annotation, False, context, node.target))
            continue

        if isinstance(node, ast.Assign):
            for target in node.targets:
                name = parse_instance_var_target(target)
                if name is not None:
                    add_var(vars, parse_var(name, None, False, context, target))

    return vars


def infer_value_type(node, context=None):
    if isinstance(node, ast.Constant):
        if node.value is None:
            return type_ref("Void")
        if isinstance(node.value, bool):
            return type_ref("Bool")
        if isinstance(node.value, int):
            return type_ref("Int")
        if isinstance(node.value, float):
            return type_ref("Float")
        if isinstance(node.value, str):
            return type_ref("String")
    return dynamic_type()


def same_type(a, b):
    return a == b


def common_var_type(vars):
    if not vars:
        return dynamic_type()

    result = vars[0]["type"]
    for var in vars[1:]:
        if not same_type(result, var["type"]):
            return dynamic_type()
    return result


def resolve_relative_module(module_name: str, level: int, module: str = None):
    if not module_name:
        return module

    parts = module_name.split(".")[:-1]
    if level > 1:
        parts = parts[:-(level - 1)]
    if module:
        parts += module.split(".")
    return ".".join(parts)


def module_search_root(path: str, module_name: str):
    directory = os.path.dirname(os.path.abspath(path))
    levels = len(module_name.split("."))
    if os.path.basename(path) != "__init__.py":
        levels -= 1
    for _ in range(max(levels, 0)):
        directory = os.path.dirname(directory)
    return directory


def find_module_source(module_name: str, current_path: str, current_module: str):
    relative_path = os.path.join(*module_name.split("."))
    search_root = module_search_root(current_path, current_module)
    cache_key = (module_name, search_root)
    cached = MODULE_SOURCE_CACHE.get(cache_key)
    if cached is not None and os.path.isfile(cached):
        return cached

    roots = [search_root, *sys.path]
    visited = set()

    for root in roots:
        root = os.path.abspath(root or os.curdir)
        if root in visited:
            continue
        visited.add(root)

        module_path = os.path.join(root, relative_path + ".py")
        if os.path.isfile(module_path):
            MODULE_SOURCE_CACHE[cache_key] = module_path
            return module_path

        package_path = os.path.join(root, relative_path, "__init__.py")
        if os.path.isfile(package_path):
            MODULE_SOURCE_CACHE[cache_key] = package_path
            return package_path

    return None


def locate_imported_type_source(context, module_name: str, object_path: str):
    object_parts = object_path.split(".") if object_path else []
    current_path = context["source_map"].path
    current_module = context["python_module_name"]

    # Imported objects may themselves be modules: `from package import module`.
    # Prefer the longest source-backed module prefix and keep the remainder as the type path.
    for consumed in range(len(object_parts) - 1, -1, -1):
        candidate = ".".join([module_name, *object_parts[:consumed]])
        source = find_module_source(candidate, current_path, current_module)
        if source is not None:
            remaining = ".".join(object_parts[consumed:])
            if remaining:
                return candidate, remaining, source
    return None


def inspect_imported_type(context, module_name: str, object_path: str, visited=None):
    key = (module_name, object_path)
    visited = set() if visited is None else visited
    if key in visited:
        return None
    visited.add(key)

    qualified_name = f"{module_name}.{object_path}"
    if resolve_typing_name(qualified_name) is not None:
        return module_name, object_path
    if qualified_name in STD_HAXE_TYPES:
        return module_name, object_path

    located = locate_imported_type_source(context, module_name, object_path)
    if located is None:
        return None
    resolved_module, resolved_object, source = located

    # Follow re-exports to the module that actually owns the requested symbol.
    # For example, `dataclasses.Any` is `Any` imported from `typing`.
    first, _, rest = resolved_object.partition(".")
    _, origins = collect_source_imports(source, resolved_module)
    if first in origins:
        imported_module, imported_object = split_imported_type(origins[first], rest)
        if imported_module and imported_object:
            resolved = inspect_imported_type(
                context,
                imported_module,
                imported_object,
                visited
            )
            if resolved is not None:
                return resolved

    return resolved_module, resolved_object


def collect_module_exports(path: str):
    stat = os.stat(path)
    cache_key = (stat.st_mtime_ns, stat.st_size)
    cached = MODULE_EXPORTS_CACHE.get(path)
    if cached is not None and cached[0] == cache_key:
        return cached[1]

    _, tree, _ = load_source_ast(path)

    public_names = collect_public_names(tree)
    if public_names is not None:
        exports = public_names
    else:
        exports = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                exports.add(node.name)
            elif isinstance(node, getattr(ast, "TypeAlias", ())):
                if isinstance(node.name, ast.Name):
                    exports.add(node.name.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                exports.add(node.target.id)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    exports.update(parse_assign_targets(target))
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    exports.add(alias.asname or alias.name.split(".", 1)[0])
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name != "*":
                        exports.add(alias.asname or alias.name)
        exports = {name for name in exports if not name.startswith("_")}

    MODULE_EXPORTS_CACHE[path] = (cache_key, exports)
    return exports


def collect_imports(tree, module_name: str, path: str, source_map: SourceMap):
    imports = {}
    origins = {}

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    imports[alias.asname] = alias.name
                    origins[alias.asname] = {
                        "module": alias.name,
                        "object": None,
                        "pos": source_map.name_pos(alias, alias.name)
                    }
                else:
                    name = alias.name.split(".")[0]
                    imports[name] = name
                    origins[name] = {
                        "module": name,
                        "object": None,
                        "pos": source_map.name_pos(alias, name)
                    }
            continue

        if isinstance(node, ast.ImportFrom):
            module = node.module
            if node.level > 0:
                module = resolve_relative_module(module_name, node.level, module)
            if not module:
                continue

            for alias in node.names:
                if alias.name == "*":
                    source = find_module_source(module, path, module_name)
                    if source is not None:
                        for name in collect_module_exports(source):
                            imports[name] = f"{module}.{name}"
                            origins[name] = {"module": module, "object": name}
                    continue
                name = alias.asname if alias.asname else alias.name
                imports[name] = f"{module}.{alias.name}"
                origins[name] = {
                    "module": module,
                    "object": alias.name,
                    "pos": source_map.name_pos(alias, alias.name)
                }

    return imports, origins


def collect_source_imports(path: str, module_name: str):
    stat = os.stat(path)
    cache_key = (stat.st_mtime_ns, stat.st_size, module_name)
    cached = MODULE_IMPORTS_CACHE.get(path)
    if cached is not None and cached[0] == cache_key:
        return cached[1]

    _, tree, source_map = load_source_ast(path)
    result = collect_imports(tree, module_name, path, source_map)
    MODULE_IMPORTS_CACHE[path] = (cache_key, result)
    return result


def collect_class_names(nodes, prefix: str = ""):
    names = set()

    for node in nodes:
        if isinstance(node, ast.ClassDef):
            name = f"{prefix}.{node.name}" if prefix else node.name
            names.add(name)
            names.update(collect_class_names(node.body, name))

    return names


def collect_annotation_names(node):
    names = set()

    def visit_type(type_node):
        if type_node is None:
            return

        if isinstance(type_node, ast.Constant) and isinstance(type_node.value, str):
            try:
                visit_type(ast.parse(type_node.value, mode="eval").body)
            except SyntaxError:
                pass
            return

        if isinstance(type_node, ast.Name):
            names.add(type_node.id)
            return

        if isinstance(type_node, ast.Attribute):
            full_name = ast_name(type_node)
            names.add(full_name)
            names.add(full_name.rsplit(".", 1)[-1])
            return

        for child in ast.iter_child_nodes(type_node):
            visit_type(child)

    class AnnotationVisitor(ast.NodeVisitor):
        def visit_arg(self, arg):
            visit_type(arg.annotation)

        def visit_FunctionDef(self, func):
            for arg in func.args.posonlyargs + func.args.args + func.args.kwonlyargs:
                self.visit_arg(arg)
            if func.args.vararg is not None:
                self.visit_arg(func.args.vararg)
            if func.args.kwarg is not None:
                self.visit_arg(func.args.kwarg)
            visit_type(func.returns)
            for stmt in func.body:
                self.visit(stmt)

        def visit_AsyncFunctionDef(self, func):
            self.visit_FunctionDef(func)

        def visit_AnnAssign(self, ann):
            visit_type(ann.annotation)
            self.generic_visit(ann)

        def visit_ClassDef(self, cls):
            for base in cls.bases:
                visit_type(base)
            for stmt in cls.body:
                self.visit(stmt)

    AnnotationVisitor().visit(node)
    return names


def collect_module_assignment_names(tree, public_names):
    names = set()

    for node in tree.body:
        if isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and is_public_name(node.target.id, public_names):
                names.add(node.target.id)
            continue

        if isinstance(node, ast.Assign):
            for target in node.targets:
                for name, _ in parse_assign_target_nodes(target):
                    if name != "__all__" and is_public_name(name, public_names):
                        names.add(name)

    return names


def is_expose_private_obj_call(node, context):
    if not isinstance(node, ast.Call):
        return False

    func_name = ast_name(node.func)
    if func_name == "expose_private_obj":
        return context["imports"].get("expose_private_obj", "").endswith("._utility.expose_private_obj")

    if not isinstance(node.func, ast.Attribute) or node.func.attr != "expose_private_obj":
        return False

    owner = ast_name(node.func.value)
    return owner == "_utility" or context["imports"].get(owner, "").endswith("._utility")


def collect_exposed_private_object_names(tree, public_names, context):
    names = set()

    for node in tree.body:
        if isinstance(node, ast.AnnAssign):
            if (
                isinstance(node.target, ast.Name)
                and is_public_name(node.target.id, public_names)
                and is_expose_private_obj_call(node.value, context)
            ):
                names.add(node.target.id)
            continue

        if isinstance(node, ast.Assign) and is_expose_private_obj_call(node.value, context):
            for target in node.targets:
                for name, _ in parse_assign_target_nodes(target):
                    if name != "__all__" and is_public_name(name, public_names):
                        names.add(name)

    return names


def analyze_module(path: str, module_name: str):
    source, tree, source_map = load_source_ast(path)
    key = (os.path.abspath(path), module_name)
    cached = MODULE_ANALYSIS_CACHE.get(key)
    if cached is not None and cached[0] is tree:
        return cached[1]

    imports, import_origins = collect_imports(tree, module_name, path, source_map)
    public_names = collect_public_names(tree)
    type_vars = collect_type_vars(tree)
    annotation_names = collect_annotation_names(tree)
    assignment_type_names = collect_module_assignment_names(
        tree,
        public_names
    ).intersection(annotation_names)
    assignment_type_names.difference_update(type_vars)
    assignment_type_names.update(collect_exposed_private_object_names(
        tree,
        public_names,
        {"imports": imports}
    ))
    result = {
        "source": source,
        "tree": tree,
        "source_map": source_map,
        "imports": imports,
        "import_origins": import_origins,
        "public_names": public_names,
        "type_vars": type_vars,
        "local_classes": collect_class_names(tree.body),
        "assignment_type_names": assignment_type_names
    }
    MODULE_ANALYSIS_CACHE[key] = (tree, result)
    return result


def make_synthetic_class(name: str, pos, meta):
    return {
        "name": name,
        "pos": pos,
        "meta": meta,
        "vars": [],
        "funcs": [],
        "enums": [],
        "aliases": [],
        "classes": []
    }


def is_enum_class(node, context):
    for base in node.bases:
        base_name = ast_name(base)
        if base_name in ("Enum", "enum.Enum"):
            return True
        if context["imports"].get(base_name) == "enum.Enum":
            return True
    return False


def resolved_base_name(node, context):
    target = node.value if isinstance(node, ast.Subscript) else node
    name = ast_name(target)
    first, _, rest = name.partition(".")
    if first in context["imports"]:
        name = context["imports"][first] + (f".{rest}" if rest else "")
    return name


def is_protocol_marker(node, context):
    return resolved_base_name(node, context) in (
        "Protocol",
        "typing.Protocol",
        "typing_extensions.Protocol"
    )


def is_typing_only_base(node, context):
    return resolved_base_name(node, context) in (
        "Generic",
        "Protocol",
        "typing.Generic",
        "typing.Protocol",
        "typing_extensions.Protocol"
    )


def parse_enum(node, context, class_path: str = None):
    class_path = node.name if class_path is None else f"{class_path}.{node.name}"
    vars = []

    for child in node.body:
        if isinstance(child, ast.AnnAssign):
            name = parse_class_var_target(child.target)
            if name is not None:
                enum_type = default_type(map_ast_type(child.annotation, context))
                vars.append({
                    "name": name,
                    "pos": node_name_pos(context, child.target, name, True),
                    "type": enum_type,
                    "isStatic": True,
                    "getter": "default",
                    "setter": "default"
                })
            continue

        if isinstance(child, ast.Assign):
            for target in child.targets:
                name = parse_class_var_target(target)
                if name is not None:
                    vars.append({
                        "name": name,
                        "pos": node_name_pos(context, target, name, True),
                        "type": infer_value_type(child.value, context),
                        "isStatic": True,
                        "getter": "default",
                        "setter": "default"
                    })

    return {
        "name": to_haxe_type_part(node.name),
        "pos": node_name_pos(context, node, node.name),
        "meta": object_definition_meta(context["python_module_name"], class_path),
        "type": common_var_type(vars),
        "vars": vars
    }


def base_reference(node, context):
    target = node.value if isinstance(node, ast.Subscript) else node
    raw_name = ast_name(target)
    first, _, rest = raw_name.partition(".")

    if first in context["import_origins"]:
        module_name, object_path = split_imported_type(context["import_origins"][first], rest)
        if module_name and object_path:
            return module_name, object_path

    if raw_name in context["class_nodes"]:
        return context["python_module_name"], raw_name

    return None


def find_class_definition(modules, module_name: str, object_path: str):
    haxe_module_name = to_haxe_module_name(module_name)
    class_name = "_".join(to_haxe_type_part(part) for part in object_path.split("."))

    for module in modules:
        if ".".join(module["pack"] + [module["name"]]) != haxe_module_name:
            continue
        for cls in module["classes"]:
            if cls["name"] == class_name:
                return cls
    return None


def register_module_type_stubs(context, module_name: str, module):
    def native_name(definition):
        for meta in definition.get("meta") or []:
            if meta["name"] == ":native" and meta["params"]:
                return json.loads(meta["params"][0])
        return definition["name"]

    def visit(namespace):
        for key in ("classes", "enums", "aliases"):
            for definition in namespace.get(key, []):
                register_external_stub(
                    context,
                    module_name,
                    native_name(definition),
                    definition.get("pos")
                )
                if key == "classes":
                    visit(definition)

    visit(module)


def load_base_class(node, context):
    reference = base_reference(node, context)
    if reference is None:
        return None
    module_name, object_path = reference

    if module_name == context["python_module_name"] and object_path in context["class_nodes"]:
        cached = context["parsed_classes"].get(object_path)
        if cached is not None:
            return cached
        if object_path in context["loading_classes"]:
            return None
        context["loading_classes"].add(object_path)
        try:
            parsed = parse_class(context["class_nodes"][object_path], context)
            context["parsed_classes"][object_path] = parsed
            return parsed
        finally:
            context["loading_classes"].discard(object_path)

    located = locate_imported_type_source(context, module_name, object_path)
    if located is None:
        return None
    module_name, object_path, source = located

    stat = os.stat(source)
    cache_key = (os.path.abspath(source), stat.st_mtime_ns, stat.st_size, object_path)
    cached = BASE_CLASS_CACHE.get(cache_key)
    if cached is not None:
        return cached
    if cache_key in BASE_CLASS_LOADING:
        return None

    BASE_CLASS_LOADING.add(cache_key)
    try:
        base_session = {"modules": {}, "loading": set(), "stub_modules": set()}
        modules = parse_module(source, base_session)
        source_module = next((module for module in modules if ".".join(
            module["pack"] + [module["name"]]
        ) == to_haxe_module_name(module_name)), None)
        if source_module is not None:
            register_module_type_stubs(context, module_name, source_module)
        parsed = find_class_definition(modules, module_name, object_path)
        context["inspection_session"]["stub_modules"].update(base_session["stub_modules"])
        if parsed is not None:
            BASE_CLASS_CACHE[cache_key] = parsed
        return parsed
    finally:
        BASE_CLASS_LOADING.discard(cache_key)


def class_member_key(member):
    return member["name"], member.get("isStatic", False)


def substitute_type(type_value, substitutions):
    if not isinstance(type_value, dict):
        return type_value
    name = type_value.get("name")
    if name in substitutions and not type_value.get("params") and type_value.get("fields") is None:
        return clone_type(substitutions[name])

    result = dict(type_value)
    if result.get("params") is not None:
        result["params"] = [substitute_type(param, substitutions) for param in result["params"]]
    if result.get("fields") is not None:
        result["fields"] = [
            {**field, "type": substitute_type(field.get("type"), substitutions)}
            for field in result["fields"]
        ]
    return result


def clone_type(type_value):
    return substitute_type(type_value, {})


def substitute_type_param(param, substitutions):
    result = dict(param)
    if result.get("defaultType") is not None:
        result["defaultType"] = substitute_type(result["defaultType"], substitutions)
    if result.get("constraints") is not None:
        result["constraints"] = [
            substitute_type(item, substitutions)
            for item in result["constraints"]
        ]
    if result.get("params") is not None:
        result["params"] = [
            substitute_type_param(item, substitutions)
            for item in result["params"]
        ]
    return result


def substitute_func_types(func, substitutions):
    result = dict(func)
    local_names = {param["name"] for param in func.get("params") or []}
    scoped_substitutions = {name: value for name, value in substitutions.items() if name not in local_names}
    result["type"] = substitute_type(result.get("type"), scoped_substitutions)
    result["args"] = [
        {**arg, "type": substitute_type(arg.get("type"), scoped_substitutions)}
        for arg in func.get("args", [])
    ]
    if func.get("params") is not None:
        result["params"] = [
            substitute_type_param(param, scoped_substitutions)
            for param in func["params"]
        ]
    if result.get("overloads") is not None:
        result["overloads"] = [substitute_func_types(item, scoped_substitutions) for item in result["overloads"]]
    return result


def resolved_base_members(base_type, definition):
    params = definition.get("params") or []
    args = base_type.get("params") or []
    substitutions = {
        param["name"]: arg
        for param, arg in zip(params, args)
    }

    effective = EFFECTIVE_CLASS_MEMBERS.get(id(definition))
    source_vars = effective[0] if effective is not None else definition.get("vars", [])
    source_funcs = effective[1] if effective is not None else definition.get("funcs", [])
    vars = [
        {**var, "type": substitute_type(var.get("type"), substitutions)}
        for var in source_vars
    ]
    funcs = [
        substitute_func_types(func, substitutions)
        for func in source_funcs
    ]
    return vars, funcs


def merge_base_members(vars, funcs, base_types, definitions, inherited_indices):
    var_names = {class_member_key(var) for var in vars}
    func_names = {class_member_key(func) for func in funcs}

    for index, (base_type, definition) in enumerate(zip(base_types, definitions)):
        if definition is None:
            continue

        base_vars, base_funcs = resolved_base_members(base_type, definition)
        base_funcs = [func for func in base_funcs if func["name"] != "new"]

        if index not in inherited_indices:
            for var in base_vars:
                key = class_member_key(var)
                if key not in var_names:
                    vars.append(var)
                    var_names.add(key)
            for func in base_funcs:
                key = class_member_key(func)
                if key not in func_names:
                    funcs.append(func)
                    func_names.add(key)
        else:
            var_names.update(class_member_key(var) for var in base_vars)
            func_names.update(class_member_key(func) for func in base_funcs)

    effective_vars = list(vars)
    effective_funcs = list(funcs)
    effective_var_names = {class_member_key(var) for var in effective_vars}
    effective_func_names = {class_member_key(func) for func in effective_funcs}
    for base_type, definition in zip(base_types, definitions):
        if definition is None:
            continue
        base_vars, base_funcs = resolved_base_members(base_type, definition)
        for var in base_vars:
            key = class_member_key(var)
            if key not in effective_var_names:
                effective_vars.append(var)
                effective_var_names.add(key)
        for func in base_funcs:
            key = class_member_key(func)
            if func["name"] != "new" and key not in effective_func_names:
                effective_funcs.append(func)
                effective_func_names.add(key)
    return effective_vars, effective_funcs


def parse_class(node, context, class_path: str = None):
    class_path = node.name if class_path is None else f"{class_path}.{node.name}"
    is_interface = node.name.endswith("Mixin") or any(is_protocol_marker(base, context) for base in node.bases)
    declared_specs = declared_type_param_specs(node)
    declared_names = {spec["name"] for spec in declared_specs}
    active_names = set(context.get("type_params", {}))
    legacy_specs = referenced_type_var_specs(node.bases, context, active_names | declared_names)
    params, class_context = scoped_type_params(declared_specs + legacy_specs, context)
    vars = []
    funcs = []
    enums = []
    aliases = []
    classes = []
    overloads = {}
    property_setters = {
        child.name: child
        for child in node.body
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and is_property_setter(child)
    }
    property_getters = {
        child.name
        for child in node.body
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and is_property(child)
    }

    for child in node.body:
        if isinstance(child, ast.ClassDef):
            if is_enum_class(child, class_context):
                enums.append(parse_enum(child, class_context, class_path))
            else:
                classes.append(parse_class(child, class_context, class_path))
            continue

        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if is_property_setter(child):
                if child.name not in property_getters:
                    add_var(vars, parse_var(
                        child.name,
                        property_setter_type(child),
                        False,
                        class_context,
                        child,
                        "never",
                        "default"
                    ), True)
                continue

            if is_property_deleter(child):
                continue

            if is_property(child):
                setter_node = property_setters.get(child.name)
                property_type = child.returns
                if property_type is None and setter_node is not None:
                    property_type = property_setter_type(setter_node)
                add_var(vars, parse_var(
                    child.name,
                    property_type,
                    False,
                    class_context,
                    child,
                    "default",
                    "default" if setter_node is not None else "never"
                ), True)
                continue

            for var in parse_self_assigns(child, class_context):
                add_var(vars, var)

            is_static = has_decorator(child, {"staticmethod", "classmethod"})
            skip_first_arg = not is_static or has_decorator(child, {"classmethod"})
            func = parse_func(child.name, child, skip_first_arg, is_static, class_context)
            if child.name == "__init__":
                func["name"] = "new"
                func["type"] = type_ref("Void")
            func_name = func["name"]
            if is_overload(child):
                overloads.setdefault(func_name, []).append(func)
                continue
            if func_name in overloads:
                func["overloads"] = overloads.pop(func_name)
            funcs.append(func)
            continue

        if isinstance(child, ast.AnnAssign):
            name = parse_class_var_target(child.target)
            if name is not None:
                is_static = False
                if isinstance(child.annotation, ast.Subscript):
                    annotation_name = ast.unparse(child.annotation.value).rsplit(".", 1)[-1]
                    is_static = annotation_name == "ClassVar"
                add_var(vars, parse_var(name, child.annotation, is_static, class_context, child.target))
            continue

        if isinstance(child, ast.Assign):
            for target in child.targets:
                name = parse_class_var_target(target)
                if name is not None:
                    add_var(vars, parse_var(name, None, True, class_context, target))

    for name, overload_funcs in overloads.items():
        if overload_funcs:
            func = {
                "name": name,
                "pos": overload_funcs[0]["pos"],
                "args": overload_funcs[0]["args"],
                "type": overload_funcs[0]["type"],
                "overloads": overload_funcs[1:]
            }
            if overload_funcs[0].get("params"):
                func["params"] = overload_funcs[0]["params"]
            if overload_funcs[0].get("isStatic"):
                func["isStatic"] = True
            funcs.append(func)

    if is_interface:
        vars[:] = [var for var in vars if var.get("isStatic") is not True]
        funcs[:] = [func for func in funcs if func.get("isStatic") is not True and func["name"] != "new"]

    runtime_bases = [base for base in node.bases if not is_typing_only_base(base, class_context) and ast_name(base) != "object"]
    base_definitions = [load_base_class(base, class_context) for base in runtime_bases]
    base_types = [map_ast_type(base, class_context) for base in runtime_bases]
    interface_indices = {
        index for index, (base, definition) in enumerate(zip(runtime_bases, base_definitions))
        if (
            ast_name(base.value if isinstance(base, ast.Subscript) else base)
            .rsplit(".", 1)[-1].endswith("Mixin")
            or definition is not None and definition.get("isInterface") is True
        )
    }
    concrete_indices = [index for index in range(len(runtime_bases)) if index not in interface_indices]
    primary_index = None if is_interface or not concrete_indices else concrete_indices[0]
    inherited_indices = interface_indices if is_interface else ({primary_index} if primary_index is not None else set())
    effective_vars, effective_funcs = merge_base_members(
        vars,
        funcs,
        base_types,
        base_definitions,
        inherited_indices
    )

    interfaces = []
    for index in sorted(interface_indices):
        interface_type = base_types[index]
        mark_external_stub_interface(interface_type)
        interfaces.append(interface_type)

    result = {
        "name": to_haxe_type_part(node.name),
        "pos": node_name_pos(context, node, node.name),
        "meta": object_definition_meta(context["python_module_name"], class_path),
        "vars": vars,
        "funcs": funcs,
        "enums": enums,
        "aliases": aliases,
        "classes": classes
    }
    EFFECTIVE_CLASS_MEMBERS[id(result)] = (effective_vars, effective_funcs)
    if primary_index is not None:
        result["super"] = base_types[primary_index]
    if interfaces:
        result["interfaces"] = interfaces
    if is_interface:
        result["isInterface"] = True
    if params:
        result["params"] = params
    return result


def infer_module_name_from_path(path: str):
    module_part = os.path.splitext(os.path.basename(path))[0]
    parts = [] if module_part == "__init__" else [module_part]
    directory = os.path.dirname(os.path.abspath(path))

    while os.path.exists(os.path.join(directory, "__init__.py")):
        parts.insert(0, os.path.basename(directory))
        directory = os.path.dirname(directory)

    return ".".join(parts) if parts else module_part


def collect_generated_type_names(namespace, prefix=""):
    names = set()
    for key in ("enums", "aliases", "classes"):
        for item in namespace.get(key, []):
            name = f"{prefix}_{item['name']}" if prefix else item["name"]
            names.add(name)
            if key == "classes":
                names.update(collect_generated_type_names(item, name))
    return names


def merge_module_stub(module, module_name: str):
    stub = MODULE_STUBS.get(module_name)
    if stub is None:
        return module

    existing_names = collect_generated_type_names(module)
    for cls in stub["classes"]:
        if cls["name"] not in existing_names:
            module["classes"].append(cls)
            existing_names.add(cls["name"])
    return module


def parse_module(path: str, session=None):
    if not os.path.exists(path):
        raise FileNotFoundError(f"File not found: {path}")

    path = os.path.abspath(path)
    module_name = infer_module_name_from_path(path)
    if session is None:
        session = {"modules": {}, "loading": set(), "stub_modules": set()}
    else:
        session.setdefault("stub_modules", set())
    if module_name in session["modules"]:
        return [session["modules"][module_name]]
    if module_name in session["loading"]:
        return []
    session["loading"].add(module_name)

    _, tree, _ = load_source_ast(path)
    cached = PARSED_MODULE_CACHE.get(path)
    if cached is not None and cached[0] is tree:
        module = merge_module_stub(cached[1], module_name)
        session["stub_modules"].update(cached[2])
        session["modules"][module_name] = module
        session["loading"].discard(module_name)
        return [module]

    stubs_before = set(session["stub_modules"])
    analysis = analyze_module(path, module_name)
    source = analysis["source"]
    tree = analysis["tree"]
    source_map = analysis["source_map"]

    haxe_module_name = to_haxe_module_name(module_name)
    module_pack, haxe_module_part = haxe_module_parts(module_name)
    root_package = module_name.split(".", 1)[0] if "." in module_name else ""
    imports = analysis["imports"]
    import_origins = analysis["import_origins"]
    local_classes = analysis["local_classes"]
    public_names = analysis["public_names"]
    type_vars = analysis["type_vars"]
    assignment_type_names = analysis["assignment_type_names"]
    context = {
        "aliases": {},
        "imports": imports,
        "import_origins": import_origins,
        "inspection_session": session,
        "root_package": root_package,
        "local_classes": local_classes,
        "local_types": local_classes.union(assignment_type_names),
        "class_nodes": {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)},
        "parsed_classes": {},
        "loading_classes": set(),
        "type_vars": type_vars,
        "type_params": {},
        "haxe_module_name": haxe_module_name,
        "python_module_name": module_name,
        "source_map": source_map,
    }
    aliases, alias_positions, alias_params = collect_aliases(tree, context, public_names)
    context["aliases"] = aliases
    context["_type_cache"] = {}

    vars = []
    funcs = []
    enums = []
    classes = []
    overloads = {}

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if is_public_name(node.name, public_names):
                func = parse_func(node.name, node, context=context)
                if is_overload(node):
                    overloads.setdefault(node.name, []).append(func)
                    continue
                if node.name in overloads:
                    func["overloads"] = overloads.pop(node.name)
                funcs.append(func)
            continue

        if isinstance(node, ast.ClassDef):
            if is_enum_class(node, context):
                enums.append(parse_enum(node, context))
            else:
                parsed_class = context["parsed_classes"].get(node.name)
                if parsed_class is None:
                    parsed_class = parse_class(node, context)
                    context["parsed_classes"][node.name] = parsed_class
                classes.append(parsed_class)
            continue

        if isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id in type_vars:
                continue
            if isinstance(node.target, ast.Name) and node.target.id in aliases:
                continue
            if isinstance(node.target, ast.Name) and is_public_name(node.target.id, public_names):
                if node.target.id in assignment_type_names:
                    classes.append(make_synthetic_class(
                        to_haxe_type_part(node.target.id),
                        node_name_pos(context, node.target, node.target.id),
                        object_definition_meta(module_name, node.target.id)
                    ))
                    continue
                vars.append(parse_var(node.target.id, node.annotation, context=context, name_node=node.target))
            continue

        if isinstance(node, ast.Assign):
            for target in node.targets:
                for var_name, target_node in parse_assign_target_nodes(target):
                    if var_name in type_vars or var_name in aliases or var_name == "__all__":
                        continue
                    if is_public_name(var_name, public_names):
                        if var_name in assignment_type_names:
                            classes.append(make_synthetic_class(
                                to_haxe_type_part(var_name),
                                node_name_pos(context, target_node, var_name),
                                object_definition_meta(module_name, var_name)
                            ))
                            continue
                        vars.append(parse_var(var_name, context=context, name_node=target_node))

    for name, overload_funcs in overloads.items():
        if overload_funcs:
            func = {
                "name": name,
                "pos": overload_funcs[0]["pos"],
                "args": overload_funcs[0]["args"],
                "type": overload_funcs[0]["type"],
                "overloads": overload_funcs[1:]
            }
            if overload_funcs[0].get("params"):
                func["params"] = overload_funcs[0]["params"]
            funcs.append(func)

    module = {
        "name": haxe_module_part,
        "pack": module_pack,
        "file": os.path.abspath(path),
        "meta": module_definition_meta(module_name),
        "vars": vars,
        "funcs": funcs,
        "enums": enums,
        "aliases": [
            {
                "name": to_haxe_type_part(name),
                "pos": alias_positions[name],
                "type": type,
                **({"params": alias_params[name]} if name in alias_params else {})
            }
            for name, type in aliases.items()
        ],
        "classes": classes,
    }

    merge_module_stub(module, module_name)
    PARSED_MODULE_CACHE[path] = (
        tree,
        module,
        frozenset(session["stub_modules"] - stubs_before)
    )
    session["modules"][module_name] = module
    session["loading"].discard(module_name)
    return [module]


def inspection_result(path: str):
    try:
        session = {"modules": {}, "loading": set(), "stub_modules": set()}
        modules = parse_module(path, session)
        inspected_names = {
            infer_module_name_from_path(module["file"])
            for module in modules
            if module.get("file")
        }
        stub_modules = [
            MODULE_STUBS[name]
            for name in sorted(session["stub_modules"])
            if name not in inspected_names and name not in INSPECTED_MODULES
        ]
        modules = stub_modules + modules
        INSPECTED_MODULES.update(inspected_names)
        return {
            "status": "ok",
            "modules": modules
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


if __name__ == "__main__":
    for line in sys.stdin:
        path = line.strip()
        if not path:
            continue

        print(json.dumps(inspection_result(path), separators=(",", ":")), flush=True)
